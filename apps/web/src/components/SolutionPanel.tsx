"use client";

import React from "react";
import {
  AlertTriangle,
  Compass,
  Eye,
  MapPin,
  RotateCcw,
  Share2,
  ShieldAlert,
  Timer,
} from "lucide-react";
import type {
  BlockReason,
  LineupSolution,
  SpotSolveSummary,
  StandingSpot,
  Vec3,
} from "@dvalolineup/api-types";
import { bounceColor, compassLabel } from "@/lib/fov";
import type { InteractionMode } from "@/store/useLineupStore";

interface SolutionPanelProps {
  mode: InteractionMode;
  spots: StandingSpot[];
  selectedTarget: Vec3 | null;
  selectedSpotId: string | null;
  targetSummaries: SpotSolveSummary[];
  spotSolutions: LineupSolution[];
  selectedSolutionId: string | null;
  blockReason: BlockReason | null;
  blockDetail: string | null;
  solving: boolean;
  solveError: string | null;
  showAllArcs: boolean;
  onToggleShowAllArcs: () => void;
  onSelectSpot: (id: string) => void;
  onSelectSolution: (id: string) => void;
  onOpenAimView: (solutionId: string) => void;
  onShare: () => void;
  onClear: () => void;
}

const BLOCK_LABELS: Record<BlockReason, string> = {
  out_of_range: "OUT OF RANGE",
  blocked_by_skybox: "BLOCKED BY SKYBOX",
  blocked_by_geometry: "BLOCKED BY GEOMETRY",
  no_valid_bounce_plane: "NO BOUNCE WALL",
  timeout: "SOLVER TIMEOUT",
};

function ChargeBars({ level, maxBars }: { level: number; maxBars: number }) {
  if (maxBars <= 0) return null;
  return (
    <div className="flex items-center gap-0.5" title={`Charge level ${level} / ${maxBars}`}>
      {Array.from({ length: maxBars }).map((_, i) => (
        <span
          key={i}
          className={`h-2 w-4 rounded-[2px] border ${
            i < level
              ? "border-sky-300 bg-sky-400 shadow-[0_0_6px_rgba(56,189,248,0.65)]"
              : "border-slate-700 bg-slate-900"
          }`}
        />
      ))}
      <span className="ml-1 font-mono text-[9px] text-slate-400">
        {level === 0 ? "TAP" : `${level}/${maxBars}`}
      </span>
    </div>
  );
}

function ForgivenessPill({ sol }: { sol: LineupSolution }) {
  const styles =
    sol.forgiveness_tier === "forgiving"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/40"
      : sol.forgiveness_tier === "medium"
      ? "bg-amber-500/15 text-amber-300 border-amber-500/40"
      : "bg-rose-500/15 text-rose-300 border-rose-500/40";
  return (
    <span
      title={`±0.20° aim perturbation max drift: ${sol.max_drift_m.toFixed(2)} m`}
      className={`rounded border px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase ${styles}`}
    >
      {sol.forgiveness_tier}
    </span>
  );
}

export function SolutionPanel({
  mode,
  spots,
  selectedTarget,
  selectedSpotId,
  targetSummaries,
  spotSolutions,
  selectedSolutionId,
  blockReason,
  blockDetail,
  solving,
  solveError,
  showAllArcs,
  onToggleShowAllArcs,
  onSelectSpot,
  onSelectSolution,
  onOpenAimView,
  onShare,
  onClear,
}: SolutionPanelProps) {
  const spotById = new Map(spots.map((s) => [s.id, s]));
  const selectedSpot = selectedSpotId ? spotById.get(selectedSpotId) : null;
  const validSummaries = targetSummaries.filter((s) => s.valid);

  return (
    <aside className="flex max-h-[calc(100vh-19.5rem)] w-[328px] flex-col overflow-hidden rounded-xl border border-slate-700/75 bg-panel/90 shadow-2xl backdrop-blur-md">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-800 px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <Compass className="h-3.5 w-3.5 text-valoCyan" />
          <span className="text-xs font-bold uppercase tracking-wider text-slate-100">
            {mode === "target-first" ? "Lineup Solutions" : "Anchor Calculator"}
          </span>
        </div>
        <div className="flex items-center gap-1">
          {selectedTarget && mode === "target-first" && validSummaries.length > 1 && (
            <button
              onClick={onToggleShowAllArcs}
              className={`rounded px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase transition ${
                showAllArcs
                  ? "bg-sky-500/20 text-sky-300 ring-1 ring-sky-400/50"
                  : "bg-slate-800 text-slate-400 hover:text-white"
              }`}
            >
              All Arcs
            </button>
          )}
          {selectedTarget && (
            <button
              onClick={onClear}
              title="Reset target & standing spot"
              className="rounded p-1 text-slate-400 transition hover:bg-slate-800 hover:text-white"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 space-y-3 overflow-y-auto px-3.5 py-3">
        {solveError && (
          <div className="flex items-start gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <span>{solveError}</span>
          </div>
        )}

        {/* Empty onboarding prompt */}
        {!selectedTarget && (
          <div className="rounded-lg border border-dashed border-slate-700 bg-slate-900/50 p-4 text-center">
            <MapPin className="mx-auto mb-2 h-6 w-6 text-valoRed/80" />
            <p className="text-xs font-semibold text-valoSand">
              {mode === "target-first"
                ? "Click any surface on the 3D map"
                : selectedSpot
                ? `Anchored at ${selectedSpot.label}`
                : "Pick a forced standing anchor"}
            </p>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
              {mode === "target-first"
                ? "The Rust physics server will test every repeatable standing spot and highlight valid 0-, 1-, and 2-bounce trajectories."
                : "Now click anywhere on the 3D map or 2D minimap to compute exact angles from this anchor."}
            </p>
          </div>
        )}

        {/* Stand-first anchor picker dropdown */}
        {mode === "stand-first" && (
          <div className="space-y-1">
            <label className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              Forced Standing Spot ({spots.length})
            </label>
            <select
              value={selectedSpotId || ""}
              onChange={(e) => onSelectSpot(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-valoSand outline-none focus:border-valoRed"
            >
              <option value="" disabled>
                Choose a standing anchor...
              </option>
              {spots.map((s) => (
                <option key={s.id} value={s.id}>
                  [{s.side.toUpperCase().slice(0, 3)}] {s.zone} — {s.label}
                </option>
              ))}
            </select>
          </div>
        )}

        {/* Target-first valid standing spots strip */}
        {mode === "target-first" && selectedTarget && targetSummaries.length > 0 && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              <span>Valid Standing Spots</span>
              <span className="font-mono text-sky-300">
                {validSummaries.length} / {targetSummaries.length}
              </span>
            </div>
            {validSummaries.length > 0 && (
              <div className="flex max-h-24 flex-wrap gap-1 overflow-y-auto pr-0.5">
                {validSummaries.map((sum) => {
                  const spot = spotById.get(sum.standing_spot_id);
                  if (!spot) return null;
                  const active = spot.id === selectedSpotId;
                  const col = bounceColor(sum.min_bounces ?? 0);
                  return (
                    <button
                      key={spot.id}
                      onClick={() => onSelectSpot(spot.id)}
                      className={`flex items-center gap-1 rounded-md border px-2 py-1 text-[10px] font-semibold transition ${
                        active
                          ? "border-valoRed bg-valoRed/20 text-white"
                          : "border-slate-800 bg-slate-900/70 text-slate-300 hover:border-slate-600"
                      }`}
                    >
                      <span
                        className="h-1.5 w-1.5 rounded-full"
                        style={{ backgroundColor: col }}
                      />
                      <span className="max-w-[130px] truncate">{spot.label}</span>
                      <span className="font-mono text-[9px] text-slate-400">
                        {sum.min_bounces}B
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* Active standing spot positioning instructions */}
        {selectedSpot && (
          <div className="rounded-lg border border-slate-800 bg-slate-900/75 p-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="truncate text-xs font-bold text-white">
                  {selectedSpot.label}
                </div>
                <div className="font-mono text-[10px] text-slate-400">
                  {selectedSpot.zone} ·{" "}
                  <span className="uppercase">{selectedSpot.side}</span> · (
                  {selectedSpot.position[0].toFixed(1)}, {selectedSpot.position[1].toFixed(1)},{" "}
                  {selectedSpot.position[2].toFixed(1)})
                </div>
              </div>
              {selectedTarget && spotSolutions.length > 0 && (
                <button
                  onClick={onShare}
                  title="Copy shareable short link"
                  className="shrink-0 rounded-md border border-slate-700 bg-slate-800 p-1.5 text-slate-200 transition hover:border-valoRed hover:text-white"
                >
                  <Share2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
            {selectedSpot.notes && (
              <p className="mt-1.5 text-[11px] leading-snug text-slate-300/90">
                {selectedSpot.notes}
              </p>
            )}
          </div>
        )}

        {/* Block diagnostic card */}
        {selectedTarget && !solving && spotSolutions.length === 0 && blockReason && (
          <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 p-3">
            <div className="flex items-center gap-2 font-mono text-[11px] font-bold text-amber-300">
              <ShieldAlert className="h-4 w-4 shrink-0" />
              {BLOCK_LABELS[blockReason]}
            </div>
            {blockDetail && (
              <p className="mt-1 text-[11px] leading-relaxed text-amber-100/80">
                {blockDetail}
              </p>
            )}
          </div>
        )}

        {/* Ranked Lineup Cards */}
        {spotSolutions.length > 0 && (
          <div className="space-y-2">
            <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              <span>Ranked Arcs ({spotSolutions.length})</span>
              {selectedTarget && (
                <span className="font-mono text-slate-500">
                  T({selectedTarget[0].toFixed(1)}, {selectedTarget[1].toFixed(1)},{" "}
                  {selectedTarget[2].toFixed(1)})
                </span>
              )}
            </div>
            {spotSolutions.map((sol) => {
              const active =
                sol.id === selectedSolutionId ||
                (!selectedSolutionId && sol.id === spotSolutions[0]?.id);
              const col = bounceColor(sol.bounces);
              return (
                <div
                  key={sol.id}
                  onClick={() => onSelectSolution(sol.id)}
                  className={`cursor-pointer rounded-lg border p-2.5 transition ${
                    active
                      ? "border-valoRed/80 bg-panelElevated shadow-lg"
                      : "border-slate-800 bg-slate-900/55 hover:border-slate-600"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <div className="flex flex-wrap items-center gap-1">
                      <span
                        className="rounded px-1.5 py-0.5 font-mono text-[9px] font-extrabold uppercase text-slate-950"
                        style={{ backgroundColor: col }}
                      >
                        {sol.bounces === 0
                          ? "DIRECT"
                          : `${sol.bounces} BOUNCE${sol.bounces > 1 ? "S" : ""}`}
                      </span>
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase text-slate-300">
                        {sol.arc_kind}
                      </span>
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase text-slate-200">
                        {sol.throw_type}
                      </span>
                    </div>
                    <ForgivenessPill sol={sol} />
                  </div>

                  {sol.charge_bars > 0 && (
                    <div className="mt-2">
                      <ChargeBars level={sol.charge_level} maxBars={sol.charge_bars} />
                    </div>
                  )}

                  <div className="mt-2 grid grid-cols-4 gap-1 rounded-md bg-slate-950/65 p-1.5 font-mono text-[10px]">
                    <div>
                      <div className="text-[8px] uppercase text-slate-500">YAW</div>
                      <div className="font-bold text-slate-100">
                        {sol.yaw_deg.toFixed(1)}°{" "}
                        <span className="text-[8px] text-slate-400">
                          {compassLabel(sol.yaw_deg)}
                        </span>
                      </div>
                    </div>
                    <div>
                      <div className="text-[8px] uppercase text-slate-500">PITCH</div>
                      <div className="font-bold text-slate-100">
                        {sol.pitch_deg >= 0 ? "+" : ""}
                        {sol.pitch_deg.toFixed(1)}°
                      </div>
                    </div>
                    <div>
                      <div className="flex items-center gap-0.5 text-[8px] uppercase text-slate-500">
                        <Timer className="h-2.5 w-2.5" />
                        AIR
                      </div>
                      <div className="font-bold text-slate-100">
                        {sol.flight_time.toFixed(2)}s
                      </div>
                    </div>
                    <div>
                      <div className="text-[8px] uppercase text-slate-500">ERR</div>
                      <div className="font-bold text-emerald-300">
                        {(sol.error_m * 100).toFixed(0)}cm
                      </div>
                    </div>
                  </div>

                  {active && (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenAimView(sol.id);
                      }}
                      className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-md bg-valoRed px-3 py-1.5 text-[11px] font-bold uppercase tracking-wider text-white shadow transition hover:bg-rose-500"
                    >
                      <Eye className="h-3.5 w-3.5" />
                      Open 103° First-Person Aim View
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </aside>
  );
}
