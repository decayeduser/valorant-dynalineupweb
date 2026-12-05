"use client";

import React, { useMemo, useState } from "react";
import { Map as MapIcon, Minimize2 } from "lucide-react";
import type {
  LineupSolution,
  MapDetail,
  SpotSolveSummary,
  Vec3,
} from "@dvalolineup/api-types";
import { publicAssetUrl, resolveAssetUrl } from "@/lib/api";
import { bounceColor } from "@/lib/fov";

interface Minimap2DProps {
  mapDetail: MapDetail;
  selectedTarget: Vec3 | null;
  selectedSpotId: string | null;
  targetSummaries: SpotSolveSummary[];
  activeSolution: LineupSolution | null;
  effectRadius: number;
  visible: boolean;
  onToggle: () => void;
  onClickTarget: (pos: Vec3) => void;
  onSelectSpot: (spotId: string) => void;
}

export function Minimap2D({
  mapDetail,
  selectedTarget,
  selectedSpotId,
  targetSummaries,
  activeSolution,
  effectRadius,
  visible,
  onToggle,
  onClickTarget,
  onSelectSpot,
}: Minimap2DProps) {
  const [imgFallback, setImgFallback] = useState(false);
  const [targetY, setTargetY] = useState<number>(0.04);

  const mt = mapDetail.map.minimap_transform;
  const imgSrc = imgFallback
    ? resolveAssetUrl(mapDetail.map.minimap_url)
    : publicAssetUrl(`/maps/${mapDetail.map.slug}/minimap.svg`);

  const toPxX = (x: number) => ((x - mt.min_x) / (mt.max_x - mt.min_x)) * mt.width;
  const toPxY = (z: number) => ((z - mt.min_z) / (mt.max_z - mt.min_z)) * mt.height;
  const pxPerMeter = mt.width / (mt.max_x - mt.min_x);

  const summaryMap = useMemo(() => {
    const m = new Map<string, SpotSolveSummary>();
    for (const s of targetSummaries) m.set(s.standing_spot_id, s);
    return m;
  }, [targetSummaries]);

  if (!visible) {
    return (
      <button
        onClick={onToggle}
        className="flex items-center gap-2 rounded-lg border border-slate-700/80 bg-panel/90 px-3 py-2 text-xs font-semibold text-valoSand shadow-xl backdrop-blur transition hover:border-valoRed/70"
      >
        <MapIcon className="h-3.5 w-3.5 text-valoRed" />
        2D Minimap
      </button>
    );
  }

  const handleSvgClick = (e: React.MouseEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const fx = (e.clientX - rect.left) / rect.width;
    const fy = (e.clientY - rect.top) / rect.height;
    const wx = mt.min_x + fx * (mt.max_x - mt.min_x);
    const wz = mt.min_z + fy * (mt.max_z - mt.min_z);
    onClickTarget([wx, targetY, wz]);
  };

  const arcPoints = activeSolution
    ? activeSolution.trajectory.map((p) => `${toPxX(p[0]).toFixed(1)},${toPxY(p[2]).toFixed(1)}`).join(" ")
    : "";

  return (
    <div className="w-[248px] overflow-hidden rounded-xl border border-slate-700/80 bg-panel/92 shadow-2xl backdrop-blur-md">
      <div className="flex items-center justify-between border-b border-slate-800 px-2.5 py-1.5">
        <div className="flex items-center gap-1.5">
          <MapIcon className="h-3.5 w-3.5 text-valoRed" />
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-200">
            Minimap Target
          </span>
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={() => setTargetY(targetY > 1 ? 0.04 : 3.6)}
            title="Toggle ground (0m) vs Heaven elevation (3.6m) for 2D minimap clicks"
            className={`rounded px-1.5 py-0.5 font-mono text-[9px] font-bold transition ${
              targetY > 1
                ? "bg-sky-500/20 text-sky-300 ring-1 ring-sky-400/50"
                : "bg-slate-800 text-slate-400 hover:text-slate-200"
            }`}
          >
            {targetY > 1 ? "Y:3.6m" : "Y:0m"}
          </button>
          <button
            onClick={onToggle}
            className="rounded p-0.5 text-slate-400 hover:bg-slate-800 hover:text-white"
            aria-label="Collapse minimap"
          >
            <Minimize2 className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <div className="relative aspect-[560/520] w-full bg-[#0d131b]">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={imgSrc}
          alt={`${mapDetail.map.name} minimap`}
          onError={() => setImgFallback(true)}
          className="pointer-events-none h-full w-full select-none object-cover opacity-90"
        />
        <svg
          viewBox={`0 0 ${mt.width} ${mt.height}`}
          onClick={handleSvgClick}
          className="absolute inset-0 h-full w-full cursor-crosshair"
        >
          {/* Active splash radius */}
          {selectedTarget && effectRadius > 0 && (
            <circle
              cx={toPxX(selectedTarget[0])}
              cy={toPxY(selectedTarget[2])}
              r={effectRadius * pxPerMeter}
              fill={activeSolution ? bounceColor(activeSolution.bounces) : "#ff4655"}
              fillOpacity={0.12}
              stroke={activeSolution ? bounceColor(activeSolution.bounces) : "#ff4655"}
              strokeOpacity={0.45}
              strokeWidth={1.6}
            />
          )}

          {/* Active projected trajectory */}
          {activeSolution && arcPoints && (
            <>
              <polyline
                points={arcPoints}
                fill="none"
                stroke={bounceColor(activeSolution.bounces)}
                strokeWidth={3.2}
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              {activeSolution.bounce_events.map((b, i) => (
                <circle
                  key={i}
                  cx={toPxX(b.position[0])}
                  cy={toPxY(b.position[2])}
                  r={5}
                  fill="#fbbf24"
                  stroke="#080d14"
                  strokeWidth={1.5}
                />
              ))}
            </>
          )}

          {/* Forced standing spots */}
          {mapDetail.standing_spots.map((spot) => {
            const sum = summaryMap.get(spot.id);
            const isSel = spot.id === selectedSpotId;
            let fill = spot.side === "attack" ? "#f87171" : spot.side === "defense" ? "#60a5fa" : "#e2e8f0";
            let op = 0.85;
            if (isSel) {
              fill = "#ff4655";
              op = 1;
            } else if (selectedTarget && sum) {
              if (sum.valid && sum.min_bounces !== null) {
                fill = bounceColor(sum.min_bounces);
                op = 1;
              } else {
                fill = "#475569";
                op = 0.45;
              }
            }
            return (
              <circle
                key={spot.id}
                cx={toPxX(spot.position[0])}
                cy={toPxY(spot.position[2])}
                r={isSel ? 8.5 : 5.8}
                fill={fill}
                fillOpacity={op}
                stroke="#080d14"
                strokeWidth={isSel ? 2.4 : 1.5}
                className="cursor-pointer transition-all"
                onClick={(e) => {
                  e.stopPropagation();
                  onSelectSpot(spot.id);
                }}
              >
                <title>{spot.label} ({spot.zone})</title>
              </circle>
            );
          })}

          {/* Clicked target reticle */}
          {selectedTarget && (
            <g transform={`translate(${toPxX(selectedTarget[0])}, ${toPxY(selectedTarget[2])})`}>
              <circle r={6.5} fill="none" stroke="#ff4655" strokeWidth={2.5} />
              <circle r={2.2} fill="#ff4655" />
            </g>
          )}
        </svg>
      </div>
      <div className="border-t border-slate-800/80 px-2.5 py-1 text-[10px] text-slate-400">
        Click anywhere to target under roofs · Click dot to select anchor
      </div>
    </div>
  );
}
