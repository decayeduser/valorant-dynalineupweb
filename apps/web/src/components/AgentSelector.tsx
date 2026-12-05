"use client";

import React, { useState } from "react";
import { ChevronLeft, Crosshair, Filter, SlidersHorizontal } from "lucide-react";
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
  onCollapse?: () => void;
}

const MODEL_LABEL: Record<Ability["physics_model"], string> = {
  multi_charge_bounce: "Multi-Charge · Bounce",
  parabolic_detonate: "Parabolic · Floor Pop",
  time_capped_drop: "Timed Vertical Drop",
};

function AgentAvatar({ agent, size = "sm" }: { agent: AgentWithAbilities; size?: "sm" | "md" }) {
  const [failed, setFailed] = useState(false);
  const dim = size === "md" ? "h-10 w-10" : "h-11 w-11";
  if (agent.icon_url && !failed) {
    return (
      /* eslint-disable-next-line @next/next/no-img-element */
      <img
        src={agent.icon_url}
        alt={agent.name}
        loading="lazy"
        onError={() => setFailed(true)}
        className={`${dim} select-none object-cover`}
      />
    );
  }
  return (
    <div
      className={`${dim} flex items-center justify-center font-mono text-xs font-black uppercase text-slate-950`}
      style={{ backgroundColor: agent.accent_color }}
    >
      {agent.name.slice(0, 2)}
    </div>
  );
}

function AbilityIcon({ ability }: { ability: Ability }) {
  const [failed, setFailed] = useState(false);
  if (ability.icon_url && !failed) {
    return (
      /* eslint-disable-next-line @next/next/no-img-element */
      <img
        src={ability.icon_url}
        alt={ability.name}
        loading="lazy"
        onError={() => setFailed(true)}
        className="h-6 w-6 select-none object-contain drop-shadow-[0_0_6px_rgba(255,255,255,0.35)]"
      />
    );
  }
  return (
    <span className="font-mono text-[11px] font-black text-white">{ability.slot}</span>
  );
}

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
  onCollapse,
}: AgentSelectorProps) {
  const [presetTab, setPresetTab] = useState<"ALL" | "A" | "B" | "MID">("ALL");
  const activeAgent = agents.find((a) => a.slug === activeAgentSlug) || agents[0];
  const activeAbility =
    activeAgent?.abilities.find((ab) => ab.id === activeAbilityId) ||
    activeAgent?.abilities[0];
  const allPresets = MAP_TARGET_PRESETS[mapSlug] || [];
  const presets =
    presetTab === "ALL" ? allPresets : allPresets.filter((p) => p.tag === presetTab);

  return (
    <aside className="valo-glass flex max-h-[calc(100vh-5.6rem)] w-[308px] flex-col overflow-hidden rounded-xl">
      {/* Selected Agent Hero Header */}
      <div className="relative flex items-center justify-between border-b border-white/10 px-3 py-2.5">
        {activeAgent ? (
          <div className="flex items-center gap-2.5">
            <div
              className="overflow-hidden rounded-lg border bg-slate-950/80 shadow-md"
              style={{ borderColor: `${activeAgent.accent_color}88` }}
            >
              <AgentAvatar agent={activeAgent} size="md" />
            </div>
            <div className="leading-tight">
              <div className="text-sm font-black uppercase tracking-wider text-white">
                {activeAgent.name}
              </div>
              <div className="mt-0.5 flex items-center gap-1.5 font-mono text-[10px] uppercase text-slate-300">
                {activeAgent.role_icon_url && (
                  /* eslint-disable-next-line @next/next/no-img-element */
                  <img
                    src={activeAgent.role_icon_url}
                    alt={activeAgent.role}
                    className="h-3 w-3 opacity-80"
                  />
                )}
                <span>{activeAgent.role}</span>
              </div>
            </div>
          </div>
        ) : (
          <span className="text-xs font-bold uppercase tracking-wider text-slate-200">
            Agents
          </span>
        )}
        <div className="flex items-center gap-1.5">
          <span className="rounded bg-white/5 px-1.5 py-0.5 font-mono text-[9px] text-slate-400">
            {agents.length} agents
          </span>
          {onCollapse && (
            <button
              onClick={onCollapse}
              title="Collapse agent panel"
              className="rounded-md p-1 text-slate-400 transition hover:bg-white/10 hover:text-white"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto px-3 py-3">
        {/* Official Agent Portrait Grid */}
        <div className="grid grid-cols-4 gap-1.5">
          {agents.map((agent) => {
            const selected = agent.slug === activeAgent?.slug;
            return (
              <button
                key={agent.slug}
                onClick={() => onSelectAgent(agent.slug)}
                title={`${agent.name} (${agent.role})`}
                className={`group relative flex flex-col items-center overflow-hidden rounded-lg border transition ${
                  selected
                    ? "border-valoRed bg-valoRed/20 ring-1 ring-valoRed/60 shadow-[0_0_16px_rgba(255,70,85,0.28)]"
                    : "border-white/10 bg-slate-900/70 hover:border-white/35"
                }`}
              >
                <div className="flex w-full items-center justify-center overflow-hidden bg-gradient-to-b from-slate-800/40 to-slate-950/90 pt-0.5 transition-transform duration-150 group-hover:scale-105">
                  <AgentAvatar agent={agent} size="sm" />
                </div>
                <span
                  className={`w-full truncate px-1 py-0.5 text-center text-[9px] font-bold uppercase tracking-wide ${
                    selected ? "bg-valoRed text-white" : "bg-slate-950/90 text-slate-300"
                  }`}
                >
                  {agent.name}
                </span>
              </button>
            );
          })}
        </div>

        {/* Official Ability Icon Cards */}
        {activeAgent && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-slate-400">
              <span>Lineup Abilities</span>
              <span className="font-mono text-[9px] text-slate-500">CALCULABLE ONLY</span>
            </div>
            <div className="space-y-1.5">
              {activeAgent.abilities.map((ab) => {
                const selected = ab.id === activeAbility?.id;
                return (
                  <button
                    key={ab.id}
                    onClick={() => onSelectAbility(ab.id)}
                    className={`flex w-full items-center gap-2.5 rounded-lg border p-2 text-left transition ${
                      selected
                        ? "border-sky-400/70 bg-panelElevated/95 shadow-[inset_0_0_20px_rgba(56,189,248,0.08)]"
                        : "border-white/10 bg-slate-900/55 hover:border-white/25"
                    }`}
                  >
                    <div
                      className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border"
                      style={{
                        borderColor: selected ? ab.config.color_hex : "rgba(255,255,255,0.12)",
                        background: selected
                          ? `radial-gradient(circle, ${ab.config.color_hex}38 0%, rgba(8,13,20,0.92) 100%)`
                          : "rgba(8,13,20,0.75)",
                      }}
                    >
                      <AbilityIcon ability={ab} />
                      <span className="absolute -bottom-1 -right-1 rounded-[3px] border border-slate-700 bg-slate-950 px-1 font-mono text-[8px] font-black text-slate-200">
                        {ab.slot}
                      </span>
                    </div>

                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-1.5">
                        <span className="truncate text-xs font-extrabold text-valoSand">
                          {ab.name}
                        </span>
                        <span
                          className={`shrink-0 rounded px-1.5 py-[1px] font-mono text-[8px] font-bold uppercase ${
                            ab.calibration_status === "calibrated"
                              ? "bg-emerald-500/20 text-emerald-300"
                              : "bg-amber-500/15 text-amber-300"
                          }`}
                        >
                          {ab.calibration_status}
                        </span>
                      </div>
                      <div className="mt-0.5 flex items-center justify-between font-mono text-[9.5px] text-slate-400">
                        <span className="truncate">{MODEL_LABEL[ab.physics_model]}</span>
                        <span className="ml-1 shrink-0 text-slate-300">
                          {ab.config.charge_speeds.length > 1
                            ? `${ab.config.charge_speeds.length}ch`
                            : `${ab.config.charge_speeds[0]}m/s`}
                          {" · ≤"}
                          {ab.config.max_bounces}B
                        </span>
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Solver Filters */}
        <div className="space-y-2 border-t border-white/10 pt-3">
          <div className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">
            <Filter className="h-3 w-3" />
            Solver Filters
          </div>

          <div className="grid grid-cols-3 gap-1 rounded-lg border border-white/5 bg-slate-950/80 p-1">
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
                        : "bg-white/15 text-white"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {side === "both" ? "All" : side}
                </button>
              );
            })}
          </div>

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
                            include_two_bounce: b >= 2,
                          })
                        }
                        className={`rounded border px-2 py-0.5 font-mono text-[10px] font-bold transition ${
                          active
                            ? "border-sky-400 bg-sky-500/20 text-sky-200"
                            : "border-white/10 bg-slate-950/70 text-slate-400 hover:border-white/25"
                        }`}
                      >
                        {b}B
                      </button>
                    );
                  })}
              </div>
            </div>
          )}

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
                  className={`rounded-md border px-2 py-1 text-[10px] font-bold uppercase transition ${
                    on
                      ? "border-emerald-400/60 bg-emerald-500/15 text-emerald-200"
                      : "border-white/10 bg-slate-950/60 text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>

          {activeAbility?.physics_model === "multi_charge_bounce" && (
            <label className="flex cursor-pointer items-center justify-between rounded-lg border border-amber-400/25 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-200">
              <span className="flex items-center gap-1.5 font-medium">
                <SlidersHorizontal className="h-3 w-3 text-amber-400" />
                2-Bounce Deep Search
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

        {/* Full-map A / B / Mid Quick Target Presets */}
        {allPresets.length > 0 && (
          <div className="space-y-2 border-t border-white/10 pt-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">
                <Crosshair className="h-3 w-3 text-valoRed" />
                Quick Targets
              </div>
              <div className="flex gap-0.5 rounded bg-slate-950/80 p-0.5 font-mono text-[9px]">
                {(["ALL", "A", "B", "MID"] as const).map((t) => (
                  <button
                    key={t}
                    onClick={() => setPresetTab(t)}
                    className={`rounded px-1.5 py-0.5 font-bold transition ${
                      presetTab === t
                        ? "bg-valoRed text-white"
                        : "text-slate-400 hover:text-white"
                    }`}
                  >
                    {t}
                  </button>
                ))}
              </div>
            </div>
            <div className="grid grid-cols-1 gap-1">
              {presets.map((p) => (
                <button
                  key={p.label}
                  onClick={() => onPickPreset(p.position)}
                  className="flex items-center justify-between rounded-md border border-white/10 bg-slate-950/55 px-2.5 py-1.5 text-left text-[11px] text-slate-200 transition hover:border-valoRed/70 hover:bg-white/5"
                >
                  <span className="truncate font-medium">{p.label}</span>
                  <span className="ml-2 shrink-0 rounded bg-white/10 px-1.5 py-0.5 font-mono text-[8.5px] font-bold text-slate-300">
                    {p.kind}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Footer solver telemetry */}
      <div className="flex items-center justify-between border-t border-white/10 bg-slate-950/75 px-3 py-2 font-mono text-[10px] text-slate-400">
        <span className="flex items-center gap-1.5">
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              solving ? "animate-ping bg-valoRed" : "bg-emerald-400"
            }`}
          />
          {solving ? "SOLVING..." : "RUST SOLVER · LIVE"}
        </span>
        {lastSolveMs !== null && !solving && (
          <span>
            {lastSolveMs.toFixed(1)}ms ·{" "}
            <span className={lastSolveCached ? "text-sky-400" : "text-emerald-400"}>
              {lastSolveCached ? "CACHE" : "CPU"}
            </span>
          </span>
        )}
      </div>
    </aside>
  );
}
