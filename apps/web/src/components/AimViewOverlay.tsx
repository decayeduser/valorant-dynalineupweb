"use client";

import React, { useRef, useState } from "react";
import {
  ArrowLeft,
  Crosshair,
  Grid3x3,
  Image as ImageIcon,
  Layers,
  RotateCcw,
  Sliders,
  X,
} from "lucide-react";
import type {
  Ability,
  AgentWithAbilities,
  LineupSolution,
  SimulateResponse,
  StandingSpot,
} from "@dvalolineup/api-types";
import {
  compassLabel,
  normalizeYawDeg,
  VALORANT_HFOV_16_9_DEG,
  VALORANT_VFOV_DEG,
} from "@/lib/fov";

interface AimViewOverlayProps {
  solution: LineupSolution;
  spot: StandingSpot | null;
  agent: AgentWithAbilities | null;
  ability: Ability | null;
  yawDeltaDeg: number;
  pitchDeltaDeg: number;
  simPreview: SimulateResponse | null;
  simulating: boolean;
  panoramaUrl: string | null;
  panoramaOpacity: number;
  panoramaYawOffsetDeg: number;
  onChangeDelta: (yawDelta: number, pitchDelta: number) => void;
  onResetDelta: () => void;
  onLoadLocalPanorama: (file: File) => void;
  onClearLocalPanorama: () => void;
  onChangePanoramaOpacity: (opacity: number) => void;
  onChangePanoramaYawOffset: (deg: number) => void;
  onExit: () => void;
}

type CrosshairStyle = "cyan" | "lineup" | "green" | "dot";

const TAN_HALF_H = Math.tan(((VALORANT_HFOV_16_9_DEG / 2) * Math.PI) / 180);
const TAN_HALF_V = Math.tan(((VALORANT_VFOV_DEG / 2) * Math.PI) / 180);

/** Exact perspective screen-percentage offset for an angle delta (degrees) at 103° HFOV (16:9). */
function horizPct(deg: number): number {
  return 50 + (50 * Math.tan((deg * Math.PI) / 180)) / TAN_HALF_H;
}

function vertPct(deg: number): number {
  // Positive deg = higher on screen (smaller CSS top%)
  return 50 - (50 * Math.tan((deg * Math.PI) / 180)) / TAN_HALF_V;
}

/**
 * Simulated 16:9-proportioned Valorant ability HUD anchor guides.
 * Helps players practice lining up HUD brackets, charge bars, diamonds, and fuel icons
 * against roof/wall corners during high empty-sky arcs (where no angle readout exists in-game).
 */
function ValorantHudLandmarkGuide({
  agentSlug,
  chargeLevel,
  chargeBars,
  bounces,
}: {
  agentSlug: string;
  chargeLevel: number;
  chargeBars: number;
  bounces: number;
}) {
  return (
    <svg
      viewBox="0 0 1920 1080"
      preserveAspectRatio="xMidYMid slice"
      className="pointer-events-none fixed inset-0 h-full w-full opacity-75"
    >
      {/* Subtle 16:9 safe reference frame corners */}
      <g stroke="rgba(236,232,225,0.22)" strokeWidth="1.5" fill="none">
        <path d="M 36 80 L 36 36 L 80 36" />
        <path d="M 1840 36 L 1884 36 L 1884 80" />
        <path d="M 36 1000 L 36 1044 L 80 1044" />
        <path d="M 1840 1044 L 1884 1044 L 1884 1000" />
      </g>

      {/* Bottom equip bar reference outline (C / Q / E / X HUD positions on 16:9) */}
      <g stroke="rgba(236,232,225,0.34)" strokeWidth="1.4" fill="rgba(15,23,34,0.14)">
        {/* HP / Shield outer ticks */}
        <line x1="575" y1="985" x2="660" y2="985" strokeDasharray="4 4" />
        <line x1="1260" y1="985" x2="1345" y2="985" strokeDasharray="4 4" />
        {/* 4 ability slot reference boxes */}
        <rect x="742" y="962" width="76" height="58" rx="3" />
        <rect x="854" y="962" width="76" height="58" rx="3" />
        <rect x="990" y="962" width="76" height="58" rx="3" />
        <rect x="1102" y="962" width="76" height="58" rx="3" />
        {/* Corner anchor diamonds commonly used for mollies */}
        <polygon points="742,955 747,960 742,965 737,960" fill="rgba(255,70,85,0.65)" stroke="none" />
        <polygon points="1178,955 1183,960 1178,965 1173,960" fill="rgba(255,70,85,0.65)" stroke="none" />
      </g>

      {/* Sova iconic bow charge curve, bounce diamonds & HUD chevron anchors */}
      {agentSlug === "sova" && (
        <g>
          {/* Charge bar curved housing below center (iconic Sova recon/shock guide) */}
          <path
            d="M 800 842 Q 960 866 1120 842"
            fill="none"
            stroke="rgba(56,189,248,0.55)"
            strokeWidth="2"
          />
          <rect
            x="832"
            y="804"
            width="78"
            height="12"
            fill={chargeLevel >= 1 ? "rgba(56,189,248,0.65)" : "rgba(56,189,248,0.08)"}
            stroke="rgba(186,230,253,0.85)"
            strokeWidth="1.5"
          />
          <rect
            x="921"
            y="804"
            width="78"
            height="12"
            fill={chargeLevel >= 2 ? "rgba(56,189,248,0.65)" : "rgba(56,189,248,0.08)"}
            stroke="rgba(186,230,253,0.85)"
            strokeWidth="1.5"
          />
          <rect
            x="1010"
            y="804"
            width="78"
            height="12"
            fill={chargeLevel >= 3 ? "rgba(56,189,248,0.65)" : "rgba(56,189,248,0.08)"}
            stroke="rgba(186,230,253,0.85)"
            strokeWidth="1.5"
          />
          {/* Left/Right Sova bracket tip anchors */}
          <path d="M 812 800 L 798 810 L 812 820" fill="none" stroke="#38bdf8" strokeWidth="2.2" />
          <path d="M 1108 800 L 1122 810 L 1108 820" fill="none" stroke="#38bdf8" strokeWidth="2.2" />
          {/* Two bounce diamond pips */}
          <polygon
            points="942,830 950,838 942,846 934,838"
            fill={bounces >= 1 ? "rgba(251,191,36,0.85)" : "none"}
            stroke="#fde68a"
            strokeWidth="1.8"
          />
          <polygon
            points="978,830 986,838 978,846 970,838"
            fill={bounces >= 2 ? "rgba(251,191,36,0.85)" : "none"}
            stroke="#fde68a"
            strokeWidth="1.8"
          />
          {/* Top center triangle tip */}
          <polygon points="960,786 966,796 954,796" fill="rgba(186,230,253,0.85)" />
          <text
            x="960"
            y="776"
            textAnchor="middle"
            fill="rgba(186,230,253,0.75)"
            fontSize="12"
            fontFamily="monospace"
            letterSpacing="2"
          >
            SOVA HUD GUIDE ({chargeLevel}/{chargeBars} CHG · {bounces}B)
          </text>
        </g>
      )}

      {/* Viper toxin fuel bar & mouse/HUD corner lineup anchor */}
      {agentSlug === "viper" && (
        <g>
          {/* Classic center-bottom toxin fuel bar */}
          <rect
            x="816"
            y="846"
            width="288"
            height="10"
            rx="2"
            fill="rgba(34,197,94,0.22)"
            stroke="rgba(134,239,172,0.85)"
            strokeWidth="1.5"
          />
          <polygon points="816,842 823,851 816,860 809,851" fill="#4ade80" />
          <polygon points="1104,842 1111,851 1104,860 1097,851" fill="#4ade80" />
          {/* Left mouse / Snake Bite icon anchor ring */}
          <rect
            x="947"
            y="792"
            width="26"
            height="38"
            rx="11"
            fill="rgba(34,197,94,0.12)"
            stroke="rgba(134,239,172,0.85)"
            strokeWidth="1.8"
          />
          <line x1="960" y1="792" x2="960" y2="810" stroke="rgba(134,239,172,0.85)" strokeWidth="1.5" />
          {/* Diagonal tick wings used for post-plant high sky mollies */}
          <line x1="775" y1="851" x2="804" y2="851" stroke="rgba(134,239,172,0.65)" strokeWidth="1.8" />
          <line x1="1116" y1="851" x2="1145" y2="851" stroke="rgba(134,239,172,0.65)" strokeWidth="1.8" />
          <text
            x="960"
            y="780"
            textAnchor="middle"
            fill="rgba(134,239,172,0.75)"
            fontSize="12"
            fontFamily="monospace"
            letterSpacing="2"
          >
            VIPER FUEL BAR &amp; HUD ANCHORS
          </text>
        </g>
      )}

      {/* Brimstone Incendiary launcher HUD brackets */}
      {agentSlug === "brimstone" && (
        <g>
          <path
            d="M 790 834 L 835 834 L 850 848 L 1070 848 L 1085 834 L 1130 834"
            fill="none"
            stroke="rgba(251,146,60,0.85)"
            strokeWidth="2"
          />
          <line x1="960" y1="836" x2="960" y2="862" stroke="#fdba74" strokeWidth="2" />
          <circle cx="850" cy="848" r="4" fill="#fb923c" />
          <circle cx="1070" cy="848" r="4" fill="#fb923c" />
          <text
            x="960"
            y="822"
            textAnchor="middle"
            fill="rgba(253,186,116,0.78)"
            fontSize="12"
            fontFamily="monospace"
            letterSpacing="2"
          >
            BRIMSTONE MOLLY HUD GUIDE
          </text>
        </g>
      )}

      {/* Generic horizontal equip wing guide for all other calculable agents */}
      {agentSlug !== "sova" && agentSlug !== "viper" && agentSlug !== "brimstone" && (
        <g>
          <path
            d="M 820 842 L 860 842 L 872 852 L 1048 852 L 1060 842 L 1100 842"
            fill="none"
            stroke="rgba(236,232,225,0.65)"
            strokeWidth="1.8"
          />
          <polygon points="960,836 966,846 954,846" fill="rgba(236,232,225,0.75)" />
          <text
            x="960"
            y="824"
            textAnchor="middle"
            fill="rgba(236,232,225,0.6)"
            fontSize="11"
            fontFamily="monospace"
            letterSpacing="2"
          >
            ABILITY HUD REFERENCE BAR
          </text>
        </g>
      )}
    </svg>
  );
}

/** Exact tangent-projected degree ruler grid calibrated to Valorant's 103° HFOV (16:9). */
function DegreeRulerOverlay({ livePitch }: { livePitch: number }) {
  const hTicks = [-35, -25, -20, -15, -10, -5, 5, 10, 15, 20, 25, 35];
  const vTicks = [-25, -20, -15, -10, -5, 5, 10, 15, 20, 25];
  const horizonDelta = -livePitch;
  const showHorizon = Math.abs(horizonDelta) < 34;

  return (
    <div className="pointer-events-none fixed inset-0 overflow-hidden">
      {/* Subtle horizontal center axis & calibrated yaw ticks */}
      <div className="absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-sky-300/20" />
      {hTicks.map((deg) => {
        const left = horizPct(deg);
        if (left < 2 || left > 98) return null;
        const major = deg % 10 === 0;
        return (
          <div
            key={`h${deg}`}
            style={{ left: `${left}%` }}
            className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2"
          >
            <div className={`w-px ${major ? "h-5 bg-sky-300/65" : "h-2.5 bg-sky-300/40"}`} />
            {major && (
              <span className="absolute left-1/2 top-6 -translate-x-1/2 font-mono text-[9px] font-bold text-sky-200/80 drop-shadow-[0_1px_2px_#000]">
                {deg > 0 ? `+${deg}°` : `${deg}°`}
              </span>
            )}
          </div>
        );
      })}

      {/* Subtle vertical center axis & calibrated pitch ticks */}
      <div className="absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-sky-300/20" />
      {vTicks.map((deg) => {
        const top = vertPct(deg);
        if (top < 6 || top > 94) return null;
        const major = deg % 10 === 0;
        return (
          <div
            key={`v${deg}`}
            style={{ top: `${top}%` }}
            className="absolute left-1/2 -translate-x-1/2 -translate-y-1/2"
          >
            <div className={`h-px ${major ? "w-5 bg-sky-300/65" : "w-2.5 bg-sky-300/40"}`} />
            {major && (
              <span className="absolute left-4 top-1/2 -translate-y-1/2 font-mono text-[9px] font-bold text-sky-200/80 drop-shadow-[0_1px_2px_#000]">
                {deg > 0 ? `+${deg}°` : `${deg}°`}
              </span>
            )}
          </div>
        );
      })}

      {/* Artificial 0° eye-level horizon line */}
      {showHorizon && (
        <div
          style={{ top: `${vertPct(horizonDelta)}%` }}
          className="absolute inset-x-16 flex -translate-y-1/2 items-center gap-2"
        >
          <span className="font-mono text-[8.5px] font-bold uppercase text-amber-300/80 drop-shadow">
            HORIZON 0°
          </span>
          <div className="h-px flex-1 border-t border-dashed border-amber-300/45" />
          <span className="font-mono text-[8.5px] font-bold uppercase text-amber-300/80 drop-shadow">
            0°
          </span>
        </div>
      )}
    </div>
  );
}

export function AimViewOverlay({
  solution,
  spot,
  agent,
  ability,
  yawDeltaDeg,
  pitchDeltaDeg,
  simPreview,
  simulating,
  panoramaUrl,
  panoramaOpacity,
  panoramaYawOffsetDeg,
  onChangeDelta,
  onResetDelta,
  onLoadLocalPanorama,
  onClearLocalPanorama,
  onChangePanoramaOpacity,
  onChangePanoramaYawOffset,
  onExit,
}: AimViewOverlayProps) {
  const [crosshair, setCrosshair] = useState<CrosshairStyle>("cyan");
  const [showRuler, setShowRuler] = useState(true);
  const [showHudGuide, setShowHudGuide] = useState(true);
  const [panoPanelOpen, setPanoPanelOpen] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const liveYaw = normalizeYawDeg(solution.yaw_deg + yawDeltaDeg);
  const livePitch = Math.max(-89.5, Math.min(89.5, solution.pitch_deg + pitchDeltaDeg));
  const isTweaked = Math.abs(yawDeltaDeg) > 0.001 || Math.abs(pitchDeltaDeg) > 0.001;

  const chColor =
    crosshair === "cyan" || crosshair === "lineup"
      ? "#00f5ff"
      : crosshair === "green"
      ? "#22ff88"
      : "#ff4655";

  const cycleCrosshair = () =>
    setCrosshair((c) =>
      c === "cyan" ? "lineup" : c === "lineup" ? "green" : c === "green" ? "dot" : "cyan"
    );

  return (
    <div className="pointer-events-none fixed inset-0 z-30 flex flex-col justify-between">
      {/* Calibrated tangent-projected degree ruler grid */}
      {showRuler && <DegreeRulerOverlay livePitch={livePitch} />}

      {/* Simulated 16:9 Valorant ability HUD landmark outlines */}
      {showHudGuide && (
        <ValorantHudLandmarkGuide
          agentSlug={agent?.slug || "default"}
          chargeLevel={solution.charge_level}
          chargeBars={solution.charge_bars}
          bounces={solution.bounces}
        />
      )}

      {/* Exact screen-center tactical crosshair */}
      <div className="fixed inset-0 flex items-center justify-center">
        {crosshair === "lineup" ? (
          <>
            {/* Famous Valorant full-screen lineup alignment cross */}
            <span
              className="fixed inset-x-0 top-1/2 h-[1px] -translate-y-1/2 opacity-80 shadow-[0_0_2px_#000]"
              style={{ backgroundColor: chColor }}
            />
            <span
              className="fixed inset-y-0 left-1/2 w-[1px] -translate-x-1/2 opacity-80 shadow-[0_0_2px_#000]"
              style={{ backgroundColor: chColor }}
            />
            <span className="h-3 w-3 rounded-full border border-white/90 shadow-[0_0_4px_#000]" />
          </>
        ) : crosshair === "dot" ? (
          <div
            className="h-2 w-2 rounded-full ring-2 ring-black/85"
            style={{ backgroundColor: chColor }}
          />
        ) : (
          <div className="relative h-10 w-10">
            <span
              className="absolute left-1/2 top-1 h-2.5 w-[2px] -translate-x-1/2 shadow-[0_0_2px_#000]"
              style={{ backgroundColor: chColor }}
            />
            <span
              className="absolute bottom-1 left-1/2 h-2.5 w-[2px] -translate-x-1/2 shadow-[0_0_2px_#000]"
              style={{ backgroundColor: chColor }}
            />
            <span
              className="absolute left-1 top-1/2 h-[2px] w-2.5 -translate-y-1/2 shadow-[0_0_2px_#000]"
              style={{ backgroundColor: chColor }}
            />
            <span
              className="absolute right-1 top-1/2 h-[2px] w-2.5 -translate-y-1/2 shadow-[0_0_2px_#000]"
              style={{ backgroundColor: chColor }}
            />
            <span
              className="absolute left-1/2 top-1/2 h-[2px] w-[2px] -translate-x-1/2 -translate-y-1/2 rounded-full"
              style={{ backgroundColor: chColor }}
            />
          </div>
        )}
      </div>

      {/* Top HUD compass strip & overlay toggles */}
      <div className="flex flex-wrap items-start justify-between gap-2 p-4">
        <button
          onClick={onExit}
          className="valo-glass pointer-events-auto flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-extrabold uppercase tracking-wider text-white transition hover:border-valoRed hover:bg-valoRed/25"
        >
          <ArrowLeft className="h-4 w-4" />
          Exit Aim View (Esc)
        </button>

        <div className="valo-glass rounded-xl px-5 py-2 text-center">
          <div className="flex items-center justify-center gap-3 font-mono text-sm font-bold text-white">
            <span>
              YAW {liveYaw.toFixed(2)}°{" "}
              <span className="text-sky-400">{compassLabel(liveYaw)}</span>
            </span>
            <span className="text-white/15">|</span>
            <span>
              PITCH {livePitch >= 0 ? "+" : ""}
              {livePitch.toFixed(2)}°
            </span>
            <span className="hidden text-white/15 sm:inline">|</span>
            <span className="hidden text-xs text-slate-300 sm:inline">
              {VALORANT_HFOV_16_9_DEG}° HFOV
            </span>
          </div>
          <div className="mt-0.5 text-[10px] text-slate-400">
            Standing:{" "}
            <span className="font-semibold text-valoSand">
              {spot?.label || solution.standing_spot_label}
            </span>
            {" · "}Valorant has no numeric angle HUD — match roof edges, HUD guide bars, or a 360° Custom-Game screenshot
          </div>
        </div>

        {/* HUD overlay tool strip */}
        <div className="pointer-events-auto flex flex-wrap items-center gap-1.5">
          <button
            onClick={cycleCrosshair}
            title="Cycle reticle (Cyan / Full-Screen Lineup Cross / Green / Dot)"
            className="valo-glass flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-[10px] font-bold uppercase text-slate-100 hover:border-white/30"
          >
            <Crosshair className="h-3.5 w-3.5" style={{ color: chColor }} />
            {crosshair === "lineup" ? "Full Cross" : crosshair}
          </button>

          <button
            onClick={() => setShowRuler((v) => !v)}
            title="Toggle tangent-projected angular degree ruler (±5°/10°/15°/20°)"
            className={`flex items-center gap-1 rounded-lg border px-2.5 py-2 text-[10px] font-bold uppercase backdrop-blur transition ${
              showRuler
                ? "border-sky-400/60 bg-sky-500/20 text-sky-200"
                : "border-white/10 bg-[#0b121c]/80 text-slate-400 hover:text-white"
            }`}
          >
            <Grid3x3 className="h-3.5 w-3.5" />
            Ruler
          </button>

          <button
            onClick={() => setShowHudGuide((v) => !v)}
            title="Toggle simulated 16:9 Valorant ability HUD landmark guides"
            className={`flex items-center gap-1 rounded-lg border px-2.5 py-2 text-[10px] font-bold uppercase backdrop-blur transition ${
              showHudGuide
                ? "border-emerald-400/60 bg-emerald-500/20 text-emerald-200"
                : "border-white/10 bg-[#0b121c]/80 text-slate-400 hover:text-white"
            }`}
          >
            <Layers className="h-3.5 w-3.5" />
            HUD Guide
          </button>

          <button
            onClick={() => setPanoPanelOpen((v) => !v)}
            title="Overlay a real stitched 360° Custom-Game panorama image for this anchor"
            className={`flex items-center gap-1 rounded-lg border px-2.5 py-2 text-[10px] font-bold uppercase backdrop-blur transition ${
              panoramaUrl || panoPanelOpen
                ? "border-valoRed/70 bg-valoRed/20 text-rose-100"
                : "border-white/10 bg-[#0b121c]/80 text-slate-300 hover:text-white"
            }`}
          >
            <ImageIcon className="h-3.5 w-3.5" />
            360° Pano
          </button>
        </div>
      </div>

      {/* Bottom HUD controls + Authentic Ability Status + Optional 360° Panorama Drawer */}
      <div className="flex flex-wrap items-end justify-between gap-4 p-4">
        {/* Micro-adjust live sensitivity check */}
        <div className="valo-glass pointer-events-auto w-[290px] rounded-xl p-3">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-[10px] font-extrabold uppercase tracking-wider text-slate-200">
              <Sliders className="h-3 w-3 text-valoRed" />
              Aim Sensitivity Check
            </span>
            {isTweaked && (
              <button
                onClick={onResetDelta}
                className="flex items-center gap-1 rounded bg-white/10 px-1.5 py-0.5 font-mono text-[9px] text-slate-200 hover:text-white"
              >
                <RotateCcw className="h-2.5 w-2.5" />
                Reset
              </button>
            )}
          </div>

          <div className="mt-2 space-y-2 font-mono text-[10px]">
            <label className="block">
              <div className="mb-0.5 flex justify-between text-slate-400">
                <span>Yaw offset</span>
                <span className="text-slate-100">
                  {yawDeltaDeg >= 0 ? "+" : ""}
                  {yawDeltaDeg.toFixed(2)}°
                </span>
              </div>
              <input
                type="range"
                min={-1.5}
                max={1.5}
                step={0.05}
                value={yawDeltaDeg}
                onChange={(e) => onChangeDelta(parseFloat(e.target.value), pitchDeltaDeg)}
                className="tactical-slider w-full"
              />
            </label>
            <label className="block">
              <div className="mb-0.5 flex justify-between text-slate-400">
                <span>Pitch offset</span>
                <span className="text-slate-100">
                  {pitchDeltaDeg >= 0 ? "+" : ""}
                  {pitchDeltaDeg.toFixed(2)}°
                </span>
              </div>
              <input
                type="range"
                min={-1.5}
                max={1.5}
                step={0.05}
                value={pitchDeltaDeg}
                onChange={(e) => onChangeDelta(yawDeltaDeg, parseFloat(e.target.value))}
                className="tactical-slider w-full"
              />
            </label>
          </div>

          <div className="mt-2 flex items-center justify-between border-t border-white/10 pt-2 font-mono text-[10px]">
            <span className="text-slate-400">
              {simulating ? "Simulating..." : isTweaked ? "Tweaked drift" : "±0.20° drift"}
            </span>
            {simPreview ? (
              <span
                className={
                  simPreview.hit_skybox
                    ? "font-bold text-rose-400"
                    : (simPreview.error_to_target_m ?? 0) > 1.5
                    ? "font-bold text-amber-300"
                    : "font-bold text-emerald-300"
                }
              >
                {simPreview.hit_skybox
                  ? "CLIPS SKYBOX"
                  : `${(simPreview.error_to_target_m ?? 0).toFixed(2)}m · ${simPreview.bounces_used}B`}
              </span>
            ) : (
              <span className="font-bold text-emerald-300">
                max {solution.max_drift_m.toFixed(2)}m ({solution.forgiveness_tier.toUpperCase()})
              </span>
            )}
          </div>
        </div>

        {/* Center Compact Ability Readout */}
        <div className="valo-glass mx-auto flex items-center gap-3.5 rounded-xl px-4 py-2.5">
          {agent?.icon_url && (
            /* eslint-disable-next-line @next/next/no-img-element */
            <img
              src={agent.icon_url}
              alt={agent.name}
              className="hidden h-10 w-10 rounded-lg border border-white/20 bg-slate-950/80 object-cover sm:block"
            />
          )}
          <div className="text-center">
            <div className="flex items-center justify-center gap-2">
              {ability?.icon_url && (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img
                  src={ability.icon_url}
                  alt={ability.name}
                  className="h-4 w-4 object-contain"
                />
              )}
              <span className="text-[11px] font-black uppercase tracking-widest text-valoSand">
                {ability?.name || "Projectile"}
              </span>
              <span className="rounded bg-valoRed/25 px-1.5 py-0.5 font-mono text-[9.5px] font-bold uppercase text-rose-100 ring-1 ring-valoRed/50">
                {solution.throw_type}
              </span>
              <span className="font-mono text-[9.5px] text-slate-300">
                {solution.flight_time.toFixed(2)}s · {solution.distance_m.toFixed(0)}m
              </span>
            </div>
            <div className="mt-1 font-mono text-[10px] text-slate-300">
              {solution.charge_bars > 0 && (
                <span className="mr-3 text-sky-300">
                  {solution.charge_level === 0
                    ? "TAP FIRE"
                    : `${solution.charge_level}/${solution.charge_bars} CHARGE`}
                </span>
              )}
              <span className="text-amber-300">
                {solution.bounces === 0
                  ? "DIRECT (0B)"
                  : `${solution.bounces} BOUNCE${solution.bounces > 1 ? "S" : ""}`}
              </span>
            </div>
          </div>
        </div>

        {/* Right 360° Panorama Overlay Controls (or balancing spacer) */}
        {panoPanelOpen ? (
          <div className="valo-glass pointer-events-auto w-[290px] rounded-xl p-3 text-[11px]">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-[10px] font-extrabold uppercase tracking-wider text-white">
                <ImageIcon className="h-3.5 w-3.5 text-valoRed" />
                360° Custom-Game Panorama
              </span>
              <button
                onClick={() => setPanoPanelOpen(false)}
                className="rounded p-0.5 text-slate-400 hover:bg-white/10 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <p className="mt-1 text-[10px] leading-snug text-slate-400">
              Preview a stitched 2:1 equirectangular screenshot captured from this anchor in a
              Valorant Custom Game (safe, stays in your browser). Save permanent URLs in{" "}
              <code>/admin</code>.
            </p>
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) onLoadLocalPanorama(file);
              }}
            />
            <div className="mt-2 flex gap-1.5">
              <button
                onClick={() => fileInputRef.current?.click()}
                className="flex-1 rounded-md bg-valoRed px-2.5 py-1.5 text-[10px] font-bold uppercase text-white hover:bg-rose-500"
              >
                {panoramaUrl ? "Replace Image" : "Load Local 360°"}
              </button>
              {panoramaUrl && (
                <button
                  onClick={onClearLocalPanorama}
                  className="rounded-md border border-white/15 bg-white/5 px-2.5 py-1.5 text-[10px] font-bold uppercase text-slate-300 hover:text-white"
                >
                  Clear
                </button>
              )}
            </div>

            {panoramaUrl && (
              <div className="mt-2.5 space-y-2 border-t border-white/10 pt-2 font-mono text-[10px]">
                <label className="block">
                  <div className="mb-0.5 flex justify-between text-slate-400">
                    <span>Blend (3D ↔ Pano)</span>
                    <span className="text-slate-100">{Math.round(panoramaOpacity * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min={0}
                    max={1}
                    step={0.05}
                    value={panoramaOpacity}
                    onChange={(e) => onChangePanoramaOpacity(parseFloat(e.target.value))}
                    className="tactical-slider w-full"
                  />
                </label>
                <label className="block">
                  <div className="mb-0.5 flex justify-between text-slate-400">
                    <span>North Yaw Align</span>
                    <span className="text-slate-100">{panoramaYawOffsetDeg.toFixed(1)}°</span>
                  </div>
                  <input
                    type="range"
                    min={-180}
                    max={180}
                    step={0.5}
                    value={panoramaYawOffsetDeg}
                    onChange={(e) => onChangePanoramaYawOffset(parseFloat(e.target.value))}
                    className="tactical-slider w-full"
                  />
                </label>
              </div>
            )}
          </div>
        ) : (
          <div className="hidden w-[290px] lg:block" />
        )}
      </div>
    </div>
  );
}
