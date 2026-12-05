"""
Multi-Provider Free/Cloud AI Vision Router:
Supports automatic failover across:
  1. Gemini API (native YouTube URL scanning + fallback lite model on 429/404)
  2. OpenRouter free vision models (OpenAI-compatible REST)
  3. Groq free Llama 4 Scout Vision (OpenAI-compatible REST)
"""

from __future__ import annotations

import base64
import json
import logging
import re
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

import requests

from .config import Settings
from .gemini_analyzer import GeminiAnalyzer, PASS1_SYSTEM_PROMPT, _build_pass1_context
from .minimap_localizer import MapRegistry
from .models import ExtractedLineup, PinCalibrationResult, VideoScanResult
from .yt_fetcher import VideoMeta

logger = logging.getLogger(__name__)

JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def _extract_json_blob(text: str) -> dict:
    raw = (text or "").strip()
    m = JSON_FENCE_RE.search(raw)
    if m:
        raw = m.group(1).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        raw = raw[start : end + 1]
    return json.loads(raw)


def _img_data_url(path: Path, mime: str = "image/jpeg") -> str:
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _openai_compat_vision(
    *,
    endpoint: str,
    api_key: str,
    model: str,
    prompt_text: str,
    images: List[Tuple[str, Path, str]],
    extra_headers: Optional[dict] = None,
    timeout: int = 90,
) -> str:
    content: List[Any] = [{"type": "text", "text": prompt_text}]
    for label, path, mime in images:
        if path.exists():
            content.append({"type": "text", "text": label})
            content.append({"type": "image_url", "image_url": {"url": _img_data_url(path, mime)}})
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    payload = {
        "model": model,
        "temperature": 0.15,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": content}],
    }
    resp = requests.post(endpoint, headers=headers, json=payload, timeout=timeout)
    if resp.status_code == 400 and "response_format" in resp.text:
        # Some free-tier models reject response_format; retry with strict JSON prompt
        payload.pop("response_format", None)
        resp = requests.post(endpoint, headers=headers, json=payload, timeout=timeout)
    if resp.status_code >= 400:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:260]}")
    data = resp.json()
    return str(data["choices"][0]["message"]["content"])


class MultiProviderRouter:
    """Routes Pass 1 video scans and Pass 2 pin calibration across configured free/cloud providers."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def has_any_provider(self) -> bool:
        return len(self.settings.configured_providers()) > 0

    def scan_video_pass1(
        self,
        *,
        meta: VideoMeta,
        registry: MapRegistry,
        agent_focus: str,
        map_hint: Optional[str],
        ensure_contact_sheets: Callable[[], List[Path]],
        on_note: Optional[Callable[[str], None]] = None,
    ) -> Tuple[VideoScanResult, str]:
        providers = self.settings.configured_providers()
        if not providers:
            raise RuntimeError(
                "No AI vision provider configured. Add GEMINI_API_KEY, OPENROUTER_API_KEY, or GROQ_API_KEY in Admin Scanner Settings."
            )

        errors: List[str] = []
        sheets_cache: Optional[List[Path]] = None

        def get_sheets() -> List[Path]:
            nonlocal sheets_cache
            if sheets_cache is None:
                sheets_cache = ensure_contact_sheets()
            return sheets_cache

        for prov in providers:
            if prov == "gemini":
                models_to_try = [self.settings.gemini_model]
                if (
                    self.settings.gemini_fallback_model
                    and self.settings.gemini_fallback_model not in models_to_try
                ):
                    models_to_try.append(self.settings.gemini_fallback_model)
                if "gemini-flash-latest" not in models_to_try:
                    models_to_try.append("gemini-flash-latest")

                for g_model in models_to_try:
                    try:
                        if on_note:
                            on_note(f"Pass 1 via Gemini ({g_model})...")
                        analyzer = GeminiAnalyzer(self.settings.gemini_api_key, g_model)
                        try:
                            res = analyzer.scan_youtube_video(
                                meta=meta,
                                registry=registry,
                                agent_focus=agent_focus,
                                map_hint=map_hint,
                            )
                            return res, f"gemini:{g_model}"
                        except Exception as direct_exc:
                            up = str(direct_exc).upper()
                            if any(k in up for k in ("404", "NOT_FOUND", "429", "RESOURCE_EXHAUSTED", "401", "403", "API_KEY")):
                                raise
                            # Media/URI limitation -> try contact sheets with same Gemini model
                            if on_note:
                                on_note("Direct YouTube URI rejected; extracting timestamped contact sheets...")
                            sheets = get_sheets()
                            if not sheets:
                                raise
                            res = analyzer.scan_youtube_video(
                                meta=meta,
                                registry=registry,
                                agent_focus=agent_focus,
                                map_hint=map_hint,
                                fallback_sheets=sheets,
                            )
                            return res, f"gemini:{g_model}"
                    except Exception as exc:
                        msg = f"gemini:{g_model} -> {str(exc)[:180]}"
                        logger.warning("Pass 1 provider failed: %s", msg)
                        errors.append(msg)
                        if on_note:
                            on_note(f"Failover: {msg[:120]}")
                        # Auth errors won't recover on another Gemini model
                        if any(k in str(exc).upper() for k in ("401", "403", "API_KEY_INVALID")):
                            break

            elif prov in {"openrouter", "groq"}:
                try:
                    sheets = get_sheets()
                    if not sheets:
                        raise RuntimeError("Could not build video contact sheets for vision model.")
                    endpoint = (
                        "https://openrouter.ai/api/v1/chat/completions"
                        if prov == "openrouter"
                        else "https://api.groq.com/openai/v1/chat/completions"
                    )
                    key = (
                        self.settings.openrouter_api_key
                        if prov == "openrouter"
                        else self.settings.groq_api_key
                    )
                    model = (
                        self.settings.openrouter_model
                        if prov == "openrouter"
                        else self.settings.groq_model
                    )
                    extra = (
                        {"HTTP-Referer": "https://decayeduser.github.io/valorant-dynalineupweb/", "X-Title": "ValoLineup AI"}
                        if prov == "openrouter"
                        else None
                    )
                    if on_note:
                        on_note(f"Pass 1 via {prov} ({model}) on {len(sheets)} contact sheet(s)...")
                    schema_json = json.dumps(VideoScanResult.model_json_schema())
                    ctx = _build_pass1_context(meta, agent_focus, map_hint, registry.valid_slugs())
                    prompt = (
                        f"{PASS1_SYSTEM_PROMPT}\n\n"
                        f"Return ONLY valid JSON matching this JSON Schema:\n{schema_json}\n\n"
                        f"Video context:\n{ctx}"
                    )
                    imgs = [(f"Contact sheet {i + 1}:", p, "image/jpeg") for i, p in enumerate(sheets[:3])]
                    raw_text = _openai_compat_vision(
                        endpoint=endpoint,
                        api_key=key,
                        model=model,
                        prompt_text=prompt,
                        images=imgs,
                        extra_headers=extra,
                    )
                    parsed = VideoScanResult.model_validate(_extract_json_blob(raw_text))
                    return parsed, f"{prov}:{model}"
                except Exception as exc:
                    msg = f"{prov} -> {str(exc)[:180]}"
                    logger.warning("Pass 1 provider failed: %s", msg)
                    errors.append(msg)
                    if on_note:
                        on_note(f"Failover: {msg[:120]}")

        raise RuntimeError("All configured AI providers failed: " + " | ".join(errors[:3]))

    def calibrate_pins_pass2(
        self,
        *,
        map_slug: str,
        lineup: ExtractedLineup,
        registry: MapRegistry,
        stand_frame: Optional[Path] = None,
        stand_minimap: Optional[Path] = None,
        aim_frame: Optional[Path] = None,
        land_frame: Optional[Path] = None,
        land_minimap: Optional[Path] = None,
    ) -> Optional[PinCalibrationResult]:
        providers = self.settings.configured_providers()
        grid_path = registry.get_annotated_map_image(map_slug)
        if grid_path is None or not grid_path.exists():
            return None

        for prov in providers:
            if prov == "gemini":
                for g_model in (self.settings.gemini_model, self.settings.gemini_fallback_model):
                    if not g_model:
                        continue
                    try:
                        analyzer = GeminiAnalyzer(self.settings.gemini_api_key, g_model)
                        res = analyzer.calibrate_pins_with_grid(
                            map_slug=map_slug,
                            lineup=lineup,
                            registry=registry,
                            stand_frame=stand_frame,
                            stand_minimap=stand_minimap,
                            aim_frame=aim_frame,
                            land_frame=land_frame,
                            land_minimap=land_minimap,
                        )
                        if res is not None:
                            return res
                    except Exception:
                        continue
            elif prov in {"openrouter", "groq"}:
                try:
                    endpoint = (
                        "https://openrouter.ai/api/v1/chat/completions"
                        if prov == "openrouter"
                        else "https://api.groq.com/openai/v1/chat/completions"
                    )
                    key = (
                        self.settings.openrouter_api_key
                        if prov == "openrouter"
                        else self.settings.groq_api_key
                    )
                    model = (
                        self.settings.openrouter_model
                        if prov == "openrouter"
                        else self.settings.groq_model
                    )
                    callouts_txt = registry.callout_prompt_table(map_slug)
                    schema_json = json.dumps(PinCalibrationResult.model_json_schema())
                    prompt = (
                        f"Pinpoint exact 0..100 coordinates on Image 1 (gridded {map_slug.upper()} reference map) "
                        f"for lineup '{lineup.title}' ({lineup.origin_callout} -> {lineup.target_callout}).\n"
                        f"Official callouts:\n{callouts_txt}\n\n"
                        f"Return ONLY valid JSON matching:\n{schema_json}"
                    )
                    imgs: List[Tuple[str, Path, str]] = [("Image 1 Reference Map:", grid_path, "image/png")]
                    for lbl, p in (
                        ("Stand minimap:", stand_minimap),
                        ("Land minimap:", land_minimap),
                        ("Stand frame:", stand_frame),
                    ):
                        if p and p.exists():
                            imgs.append((lbl, p, "image/jpeg"))
                    raw = _openai_compat_vision(
                        endpoint=endpoint,
                        api_key=key,
                        model=model,
                        prompt_text=prompt,
                        images=imgs,
                        timeout=60,
                    )
                    return PinCalibrationResult.model_validate(_extract_json_blob(raw))
                except Exception as exc:
                    logger.warning("Pass 2 %s failed: %s", prov, exc)
                    continue
        return None
