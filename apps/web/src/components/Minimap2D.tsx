"use client";

import React, { useMemo, useState } from "react";
import { Map as MapIcon, Maximize2, Minimize2, X } from "lucide-react";
import type {
  LineupSolution,
  MapDetail,
  SpotSolveSummary,
  Vec3,
} from "@dvalolineup/api-types";
import { publicAssetUrl, resolveAssetUrl } from "@/lib/api";
import { bounceColor } from "@/lib/fov";
import { estimateMapFloorY } from "@/lib/presets";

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
  const [expanded, setExpanded] = useState(false);
  const [elevMode, setElevMode] = useState<"auto" | "heaven">("auto");

  const mt = mapDetail.map.minimap_transform;
  const ver = encodeURIComponent(mapDetail.map.version || "1");
  const ext = mapDetail.map.minimap_url.endsWith(".svg") ? "svg" : "png";
  const imgSrc = imgFallback
    ? `${resolveAssetUrl(mapDetail.map.minimap_url)}?v=${ver}`
    : `${publicAssetUrl(`/maps/${mapDetail.map.slug}/minimap.${ext}`)}?v=${ver}`;

  const toPxX = (x: number) => ((x - mt.min_x) / (mt.max_x - mt.min_x)) * mt.width;
  const toPxY = (z: number) => ((z - mt.min_z) / (mt.max_z - mt.min_z)) * mt.height;
  const pxPerMeter = mt.width / (mt.max_x - mt.min_x);
  const scaleFactor = mt.width / 560; // Keep markers sharp on 1024x1024 official PNG

  const summaryMap = useMemo(() => {
    const m = new Map<string, SpotSolveSummary>();
    for (const s of targetSummaries) m.set(s.standing_spot_id, s);
    return m;
  }, [targetSummaries]);

  if (!visible) {
    return (
      <button
        onClick={onToggle}
        className="valo-glass flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-bold uppercase tracking-wider text-valoSand transition hover:border-valoRed/70"
      >
        <MapIcon className="h-3.5 w-3.5 text-valoRed" />
        Radar
      </button>
    );
  }

  const handleSvgClick = (e: React.MouseEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const fx = (e.clientX - rect.left) / rect.width;
    const fy = (e.clientY - rect.top) / rect.height;
    const wx = mt.min_x + fx * (mt.max_x - mt.min_x);
    const wz = mt.min_z + fy * (mt.max_z - mt.min_z);
    const wy =
      elevMode === "heaven"
        ? 6.2
        : estimateMapFloorY(mapDetail.map.slug, wx, wz);
    onClickTarget([wx, wy, wz]);
  };

  const arcPoints = activeSolution
    ? activeSolution.trajectory
        .map((p) => `${toPxX(p[0]).toFixed(1)},${toPxY(p[2]).toFixed(1)}`)
        .join(" ")
    : "";

  const siteCallouts = (mapDetail.map.callouts || []).filter(
    (c) => c.region === "Site" && (c.super_region === "A" || c.super_region === "B")
  );

  return (
    <div
      className={`valo-glass overflow-hidden rounded-xl transition-all duration-200 ${
        expanded ? "w-[min(410px,calc(100vw-1.5rem))]" : "w-[252px]"
      }`}
    >
      <div className="flex items-center justify-between border-b border-white/10 px-2.5 py-1.5">
        <div className="flex items-center gap-1.5">
          <MapIcon className="h-3.5 w-3.5 text-valoRed" />
          <span className="text-[10px] font-extrabold uppercase tracking-wider text-valoSand">
            {mapDetail.map.name} Radar
          </span>
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={() => setElevMode((m) => (m === "auto" ? "heaven" : "auto"))}
            title="AUTO picks real floor elevation (B 0m / Mid 1.2m / CT 2.1m / A 3.0m). Toggle HEAVEN for A Rafters (6.2m)."
            className={`rounded px-1.5 py-0.5 font-mono text-[9px] font-bold transition ${
              elevMode === "heaven"
                ? "bg-sky-500/20 text-sky-300 ring-1 ring-sky-400/50"
                : "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-400/35"
            }`}
          >
            {elevMode === "heaven" ? "RAFTERS 6.2m" : "AUTO Y"}
          </button>
          <button
            onClick={() => setExpanded((e) => !e)}
            className="rounded p-0.5 text-slate-400 hover:bg-white/10 hover:text-white"
            title={expanded ? "Shrink radar" : "Expand radar"}
          >
            {expanded ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
          </button>
          <button
            onClick={onToggle}
            className="rounded p-0.5 text-slate-400 hover:bg-white/10 hover:text-white"
            aria-label="Hide radar"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <div
        className="relative aspect-square w-full bg-[#09111a]"
        style={{
          backgroundImage:
            "linear-gradient(rgba(148,163,184,0.06) 1px, transparent 1px), linear-gradient(90deg, rgba(148,163,184,0.06) 1px, transparent 1px)",
          backgroundSize: "20px 20px",
        }}
      >
        {/* Official Riot transparent overhead minimap */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={imgSrc}
          alt={`${mapDetail.map.name} official minimap`}
          onError={() => setImgFallback(true)}
          className="pointer-events-none h-full w-full select-none object-contain opacity-95 drop-shadow-[0_2px_10px_rgba(0,0,0,0.85)]"
        />
        <svg
          viewBox={`0 0 ${mt.width} ${mt.height}`}
          onClick={handleSvgClick}
          className="absolute inset-0 h-full w-full cursor-crosshair"
        >
          {/* Official A / B site letter watermarks */}
          {siteCallouts.map((c) => (
            <text
              key={c.super_region}
              x={toPxX(c.position[0])}
              y={toPxY(c.position[2]) + 10 * scaleFactor}
              textAnchor="middle"
              fontSize={28 * scaleFactor}
              fontWeight="900"
              fill="#0a0f17"
              fillOpacity={0.55}
              stroke="#ece8e1"
              strokeOpacity={0.6}
              strokeWidth={1.2 * scaleFactor}
              style={{ pointerEvents: "none", fontFamily: "ui-sans-serif, system-ui, sans-serif" }}
            >
              {c.super_region}
            </text>
          ))}

          {/* Active ability splash radius */}
          {selectedTarget && effectRadius > 0 && (
            <circle
              cx={toPxX(selectedTarget[0])}
              cy={toPxY(selectedTarget[2])}
              r={effectRadius * pxPerMeter}
              fill={activeSolution ? bounceColor(activeSolution.bounces) : "#ff4655"}
              fillOpacity={0.16}
              stroke={activeSolution ? bounceColor(activeSolution.bounces) : "#ff4655"}
              strokeOpacity={0.6}
              strokeWidth={1.6 * scaleFactor}
            />
          )}

          {/* Active 2D projected flight arc */}
          {activeSolution && arcPoints && (
            <>
              <polyline
                points={arcPoints}
                fill="none"
                stroke={bounceColor(activeSolution.bounces)}
                strokeWidth={3.0 * scaleFactor}
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              {activeSolution.bounce_events.map((b, i) => (
                <circle
                  key={i}
                  cx={toPxX(b.position[0])}
                  cy={toPxY(b.position[2])}
                  r={4.5 * scaleFactor}
                  fill="#fbbf24"
                  stroke="#080d14"
                  strokeWidth={1.4 * scaleFactor}
                />
              ))}
            </>
          )}

          {/* Forced standing anchor spots */}
          {mapDetail.standing_spots.map((spot) => {
            const sum = summaryMap.get(spot.id);
            const isSel = spot.id === selectedSpotId;
            let fill =
              spot.side === "attack"
                ? "#f87171"
                : spot.side === "defense"
                ? "#60a5fa"
                : "#ece8e1";
            let op = 0.9;
            if (isSel) {
              fill = "#ff4655";
              op = 1;
            } else if (selectedTarget && sum) {
              if (sum.valid && sum.min_bounces !== null) {
                fill = bounceColor(sum.min_bounces);
                op = 1;
              } else {
                fill = "#334155";
                op = 0.45;
              }
            }
            return (
              <circle
                key={spot.id}
                cx={toPxX(spot.position[0])}
                cy={toPxY(spot.position[2])}
                r={(isSel ? 8.2 : 5.4) * scaleFactor}
                fill={fill}
                fillOpacity={op}
                stroke="#080d14"
                strokeWidth={(isSel ? 2.2 : 1.4) * scaleFactor}
                className="cursor-pointer"
                onClick={(e) => {
                  e.stopPropagation();
                  onSelectSpot(spot.id);
                }}
              >
                <title>
                  {spot.label} ({spot.zone})
                </title>
              </circle>
            );
          })}

          {/* Clicked target reticle */}
          {selectedTarget && (
            <g transform={`translate(${toPxX(selectedTarget[0])}, ${toPxY(selectedTarget[2])})`}>
              <circle
                r={7.0 * scaleFactor}
                fill="none"
                stroke="#ff4655"
                strokeWidth={2.3 * scaleFactor}
              />
              <circle r={2.2 * scaleFactor} fill="#ff4655" />
            </g>
          )}
        </svg>

        {/* Spawn legend micro-labels */}
        <span className="pointer-events-none absolute left-2 top-1.5 font-mono text-[8.5px] font-bold uppercase tracking-wider text-sky-300/80">
          DEF ▲
        </span>
        <span className="pointer-events-none absolute bottom-1.5 left-2 font-mono text-[8.5px] font-bold uppercase tracking-wider text-rose-300/80">
          ATK ▼
        </span>
      </div>

      <div className="border-t border-white/10 bg-slate-950/60 px-2.5 py-1 text-[9.5px] text-slate-400">
        Click map to target · Click dot to lock standing spot
      </div>
    </div>
  );
}
