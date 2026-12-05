"use client";

import React from "react";
import { Crosshair, Filter, Sparkles, SlidersHorizontal } from "lucide-react";
import type {
  Ability,
  AgentWithAbilities,
  Side,
  SolveFilters,
  Vec3,
} from "@dvalolineup/api-types";
import { MAP_TARGET_PRESETS } from "@/lib/presets";

interface AgentSelectorProps {
  mapSlug: string;
  agents: AgentWithAbilities[];
  activeAgentSlug: string;
  activeAbilityId: string;
  filters: SolveFilters;
  lastSolveMs: number | null;
  lastSolveCached: boolean;
  solving: boolean;
  onSelectAgent: (slug: string) => void;
  onSelectAbility: (id: string) => void;
  onUpdateFilters: (patch: Partial<SolveFilters>) => void;
  onPickPreset: (pos: Vec3) => void;
}

const MODEL_LABEL: Record<Ability["physics_model"], string> = {
  multi_charge_bounce: "Multi-Charge · Bounce",
  parabolic_detonate: "Parabolic · Floor Pop",
  time_capped_drop: "Timed Vertical Drop",
};

export function AgentSelector({
  mapSlug,
  agents,
  activeAgentSlug,
  activeAbilityId,
  filters,
  lastSolveMs,
  lastSolveCached,
  solving,
  onSelectAgent,
  onSelectAbility,
  onUpdateFilters,
  onPickPreset,
}: AgentSelectorProps) {
  const activeAgent = agents.find((a) => a.slug === activeAgentSlug) || agents[0];
  const activeAbility =
    activeAgent?.abilities.find((ab) => ab.id === activeAbilityId) ||
    activeAgent?.abilities[0];
  const presets = MAP_TARGET_PRESETS[mapSlug] || [];

  return (
    <aside className="flex max-h-[calc(100vh-5.75rem)] w-[292px] flex-col overflow-hidden rounded-xl border border-slate-700/75 bg-panel/90 shadow-2xl backdrop-blur-md">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-800 px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <Sparkles className="h-3.5 w-3.5 text-valoRed" />
          <span className="text-xs font-bold uppercase tracking-wider text-slate-100">
            Calculable Agents
          </span>
        </div>
        <span className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
          {agents.length} roster
        </span>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto px-3.5 py-3">
        {/* Agent grid */}
        <div className="grid grid-cols-3 gap-1.5">
          {agents.map((agent) => {
            const selected = agent.slug === activeAgent?.slug;
            return (
              <button
                key={agent.slug}
                onClick={() => onSelectAgent(agent.slug)}
                className={`group flex items-center gap-1.5 rounded-lg border px-2 py-1.5 text-left text-[11px] font-semibold transition ${
                  selected
                    ? "border-valoRed bg-valoRed/15 text-white shadow-sm"
                    : "border-slate-800 bg-slate-900/60 text-slate-300 hover:border-slate-600 hover:text-white"
                }`}
              >
                <span
                  className="h-2 w-2 shrink-0 rounded-full"
                  style={{ backgroundColor: agent.accent_color }}
                />
                <span className="truncate">{agent.name}</span>
              </button>
            );
          })}
        </div>

        {/* Ability picker */}
        {activeAgent && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              <span>{activeAgent.name} Abilities</span>
              <span className="text-slate-500">{activeAgent.role}</span>
            </div>
            <div className="space-y-1.5">
              {activeAgent.abilities.map((ab) => {
                const selected = ab.id === activeAbility?.id;
                return (
                  <button
                    key={ab.id}
                    onClick={() => onSelectAbility(ab.id)}
                    className={`w-full rounded-lg border p-2.5 text-left transition ${
                      selected
                        ? "border-sky-400/70 bg-panelElevated shadow-inner"
                        : "border-slate-800/90 bg-slate-900/50 hover:border-slate-700"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span
                          className="flex h-5 w-5 items-center justify-center rounded font-mono text-[10px] font-bold text-slate-950"
                          style={{ backgroundColor: ab.config.color_hex }}
                        >
                          {ab.slot}
                        </span>
                        <span className="text-xs font-bold text-valoSand">{ab.name}</span>
                      </div>
                      <span
                        className={`rounded px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase ${
                          ab.calibration_status === "calibrated"
                            ? "bg-emerald-500/20 text-emerald-300"
                            : "bg-amber-500/15 text-amber-300"
                        }`}
                      >
                        {ab.calibration_status}
                      </span>
                    </div>
                    <div className="mt-1.5 flex items-center justify-between font-mono text-[10px] text-slate-400">
                      <span>{MODEL_LABEL[ab.physics_model]}</span>
                      <span>
                        {ab.config.charge_speeds.length > 1
                          ? `${ab.config.charge_speeds.length} charges`
                          : `${ab.config.charge_speeds[0]} m/s`}
                        {" · "}≤{ab.config.max_bounces}B
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Filters */}
        <div className="space-y-2.5 border-t border-slate-800/90 pt-3">
          <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            <Filter className="h-3 w-3 text-slate-400" />
            Solver Filters
          </div>

          {/* Side */}
          <div className="grid grid-cols-3 gap-1 rounded-lg bg-slate-900/90 p-1">
            {(["both", "attack", "defense"] as Side[]).map((side) => {
              const active = (filters.side || "both") === side;
              return (
                <button
                  key={side}
                  onClick={() => onUpdateFilters({ side })}
                  className={`rounded-md py-1 text-[10px] font-bold uppercase tracking-wide transition ${
                    active
                      ? side === "attack"
                        ? "bg-rose-500/25 text-rose-200 ring-1 ring-rose-400/50"
                        : side === "defense"
                        ? "bg-sky-500/25 text-sky-200 ring-1 ring-sky-400/50"
                        : "bg-slate-700 text-white"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {side === "both" ? "All" : side}
                </button>
              );
            })}
          </div>

          {/* Max Bounces */}
          {activeAbility && activeAbility.config.max_bounces > 0 && (
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] text-slate-300">Max bounces</span>
              <div className="flex gap-1">
                {[0, 1, 2]
                  .filter((b) => b <= activeAbility.config.max_bounces)
                  .map((b) => {
                    const current = Math.min(
                      filters.max_bounces ?? activeAbility.config.max_bounces,
                      activeAbility.config.max_bounces
                    );
                    const active = current === b;
                    return (
                      <button
                        key={b}
                        onClick={() =>
                          onUpdateFilters({
                            max_bounces: b,
                            include_two_bounce: b >= 2 ? true : false,
                          })
                        }
                        className={`rounded border px-2 py-0.5 font-mono text-[10px] font-bold transition ${
                          active
                            ? "border-sky-400 bg-sky-500/20 text-sky-200"
                            : "border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-600"
                        }`}
                      >
                        {b}B
                      </button>
                    );
                  })}
              </div>
            </div>
          )}

          {/* Throw modifiers */}
          <div className="grid grid-cols-3 gap-1.5">
            {[
              { key: "allow_jump" as const, label: "Jump" },
              { key: "allow_crouch" as const, label: "Crouch" },
              { key: "allow_run" as const, label: "Run" },
            ].map(({ key, label }) => {
              const on = Boolean(filters[key]);
              return (
                <button
                  key={key}
                  onClick={() => onUpdateFilters({ [key]: !on })}
                  className={`rounded-md border px-2 py-1 text-[10px] font-semibold transition ${
                    on
                      ? "border-emerald-400/60 bg-emerald-500/15 text-emerald-200"
                      : "border-slate-800 bg-slate-900/60 text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>

          {/* 2-Bounce deep search notice for Sova */}
          {activeAbility?.physics_model === "multi_charge_bounce" && (
            <label className="flex cursor-pointer items-center justify-between rounded-lg border border-amber-500/25 bg-amber-500/5 px-2.5 py-1.5 text-[11px] text-amber-200/90">
              <span className="flex items-center gap-1.5">
                <SlidersHorizontal className="h-3 w-3 text-amber-400" />
                2-Bounce Search
              </span>
              <input
                type="checkbox"
                checked={Boolean(filters.include_two_bounce)}
                onChange={(e) =>
                  onUpdateFilters({
                    include_two_bounce: e.target.checked,
                    max_bounces: e.target.checked ? 2 : Math.min(filters.max_bounces ?? 1, 1),
                  })
                }
                className="h-3.5 w-3.5 accent-amber-400"
              />
            </label>
          )}
        </div>

        {/* Quick target presets */}
        {presets.length > 0 && (
          <div className="space-y-1.5 border-t border-slate-800/90 pt-3">
            <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              <Crosshair className="h-3 w-3 text-valoRed" />
              Quick Target Points
            </div>
            <div className="grid grid-cols-1 gap-1">
              {presets.map((p) => (
                <button
                  key={p.label}
                  onClick={() => onPickPreset(p.position)}
                  className="flex items-center justify-between rounded-md border border-slate-800/80 bg-slate-900/55 px-2.5 py-1.5 text-left text-[11px] text-slate-200 transition hover:border-valoRed/60 hover:bg-slate-800/70"
                >
                  <span className="truncate font-medium">{p.label}</span>
                  <span className="ml-2 shrink-0 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[9px] text-slate-400">
                    {p.tag}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Footer solver telemetry */}
      <div className="flex items-center justify-between border-t border-slate-800 bg-slate-950/60 px-3.5 py-2 font-mono text-[10px] text-slate-400">
        <span className="flex items-center gap-1.5">
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              solving ? "animate-ping bg-valoRed" : "bg-emerald-400"
            }`}
          />
          {solving ? "SOLVING..." : "RUST SOLVER"}
        </span>
        {lastSolveMs !== null && !solving && (
          <span>
            {lastSolveMs.toFixed(1)} ms ·{" "}
            <span className={lastSolveCached ? "text-sky-400" : "text-emerald-400"}>
              {lastSolveCached ? "CACHED" : "LIVE"}
            </span>
          </span>
        )}
      </div>
    </aside>
  );
}
