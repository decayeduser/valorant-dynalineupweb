"use client";

import React, { useState } from "react";
import { ArrowLeft, Crosshair, RotateCcw, Sliders } from "lucide-react";
import type {
  Ability,
  AgentWithAbilities,
  LineupSolution,
  SimulateResponse,
  StandingSpot,
} from "@dvalolineup/api-types";
import { compassLabel, normalizeYawDeg, VALORANT_HFOV_16_9_DEG } from "@/lib/fov";

interface AimViewOverlayProps {
  solution: LineupSolution;
  spot: StandingSpot | null;
  agent: AgentWithAbilities | null;
  ability: Ability | null;
  yawDeltaDeg: number;
  pitchDeltaDeg: number;
  simPreview: SimulateResponse | null;
  simulating: boolean;
  onChangeDelta: (yawDelta: number, pitchDelta: number) => void;
  onResetDelta: () => void;
  onExit: () => void;
}

type CrosshairStyle = "cyan" | "cross" | "dot";

export function AimViewOverlay({
  solution,
  spot,
  agent,
  ability,
  yawDeltaDeg,
  pitchDeltaDeg,
  simPreview,
  simulating,
  onChangeDelta,
  onResetDelta,
  onExit,
}: AimViewOverlayProps) {
  const [crosshair, setCrosshair] = useState<CrosshairStyle>("cyan");
  const liveYaw = normalizeYawDeg(solution.yaw_deg + yawDeltaDeg);
  const livePitch = Math.max(-89.5, Math.min(89.5, solution.pitch_deg + pitchDeltaDeg));
  const isTweaked = Math.abs(yawDeltaDeg) > 0.001 || Math.abs(pitchDeltaDeg) > 0.001;

  const chColor = crosshair === "cyan" ? "#00f5ff" : crosshair === "cross" ? "#22ff88" : "#ff4655";

  return (
    <div className="pointer-events-none fixed inset-0 z-30 flex flex-col justify-between">
      {/* Exact screen-center tactical crosshair */}
      <div className="fixed inset-0 flex items-center justify-center">
        {crosshair === "dot" ? (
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

      {/* Top HUD compass strip */}
      <div className="flex flex-wrap items-start justify-between gap-2 p-4">
        <button
          onClick={onExit}
          className="valo-glass pointer-events-auto flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-extrabold uppercase tracking-wider text-white transition hover:border-valoRed hover:bg-valoRed/25"
        >
          <ArrowLeft className="h-4 w-4" />
          Exit Aim View (Esc)
        </button>

        <div className="valo-glass rounded-xl px-5 py-2 text-center">
          <div className="flex items-center justify-center gap-4 font-mono text-sm font-bold text-white">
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
              {VALORANT_HFOV_16_9_DEG}° HFOV (16:9)
            </span>
          </div>
          <div className="mt-0.5 text-[10px] text-slate-400">
            Standing:{" "}
            <span className="font-semibold text-valoSand">
              {spot?.label || solution.standing_spot_label}
            </span>
            {" · "}Line up reticle against nearby roof edges, belltower, or wall corners
          </div>
        </div>

        <button
          onClick={() =>
            setCrosshair((c) => (c === "cyan" ? "cross" : c === "cross" ? "dot" : "cyan"))
          }
          className="valo-glass pointer-events-auto flex items-center gap-1.5 rounded-lg px-3 py-2 text-[11px] font-bold uppercase text-slate-200 hover:border-white/30"
        >
          <Crosshair className="h-3.5 w-3.5" style={{ color: chColor }} />
          {crosshair}
        </button>
      </div>

      {/* Bottom Valorant-inspired ability HUD + sensitivity slider */}
      <div className="flex flex-wrap items-end justify-between gap-4 p-4">
        <div className="valo-glass pointer-events-auto w-[305px] rounded-xl p-3">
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

          <div className="mt-2.5 space-y-2 font-mono text-[10px]">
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
              {simulating ? "Simulating..." : isTweaked ? "Tweaked drift" : "±0.20° solver drift"}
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

        {/* Authentic Center Ability HUD with Official Portrait & Icon */}
        <div className="valo-glass mx-auto flex items-center gap-4 rounded-xl px-5 py-3">
          {agent?.icon_url && (
            /* eslint-disable-next-line @next/next/no-img-element */
            <img
              src={agent.icon_url}
              alt={agent.name}
              className="hidden h-12 w-12 rounded-lg border border-white/20 bg-slate-950/80 object-cover sm:block"
            />
          )}
          <div className="text-center">
            <div className="flex items-center justify-center gap-2.5">
              {ability?.icon_url && (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img
                  src={ability.icon_url}
                  alt={ability.name}
                  className="h-5 w-5 object-contain drop-shadow-[0_0_6px_rgba(255,255,255,0.45)]"
                />
              )}
              <span className="text-xs font-black uppercase tracking-widest text-valoSand">
                {ability?.name || "Projectile"}
              </span>
              <span className="rounded bg-valoRed/25 px-2 py-0.5 font-mono text-[10px] font-bold uppercase text-rose-100 ring-1 ring-valoRed/50">
                {solution.throw_type}
              </span>
              <span className="font-mono text-[10px] text-slate-300">
                {solution.flight_time.toFixed(2)}s · {solution.distance_m.toFixed(0)}m
              </span>
            </div>

            {solution.charge_bars > 0 && (
              <div className="mt-2.5 flex items-center justify-center gap-1.5">
                {Array.from({ length: solution.charge_bars }).map((_, i) => (
                  <div
                    key={i}
                    className={`h-2.5 w-14 skew-x-[-14deg] rounded-[2px] border ${
                      i < solution.charge_level
                        ? "border-sky-200 bg-sky-400 shadow-[0_0_12px_rgba(56,189,248,0.8)]"
                        : "border-slate-600 bg-slate-900/90"
                    }`}
                  />
                ))}
              </div>
            )}

            <div className="mt-2 flex items-center justify-center gap-3">
              {ability && ability.config.max_bounces > 0 && (
                <div className="flex items-center gap-2">
                  {Array.from({ length: ability.config.max_bounces }).map((_, i) => (
                    <span
                      key={i}
                      className={`inline-block h-2.5 w-2.5 rotate-45 border ${
                        i < solution.bounces
                          ? "border-amber-200 bg-amber-400 shadow-[0_0_8px_rgba(251,191,36,0.85)]"
                          : "border-slate-600 bg-slate-900"
                      }`}
                    />
                  ))}
                  <span className="font-mono text-[10px] uppercase text-slate-300">
                    {solution.bounces === 0
                      ? "Direct (0B)"
                      : `${solution.bounces} Bounce${solution.bounces > 1 ? "s" : ""}`}
                  </span>
                </div>
              )}
              {solution.charge_bars > 0 && (
                <span className="font-mono text-[10px] font-bold text-sky-300">
                  {solution.charge_level === 0
                    ? "TAP FIRE"
                    : `${solution.charge_level}/${solution.charge_bars} CHARGE`}
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="hidden w-[305px] lg:block" />
      </div>
    </div>
  );
}
