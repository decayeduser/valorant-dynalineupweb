"use client";

import React from "react";
import Link from "next/link";
import {
  Box,
  Compass,
  Crosshair,
  Eye,
  Grid,
  MapPin,
  Settings2,
  Share2,
  Tag,
  Target,
} from "lucide-react";
import type { MapSummary } from "@dvalolineup/api-types";
import { MAP_CAMERA_BOOKMARKS } from "@/lib/presets";
import type { CameraMode, InteractionMode } from "@/store/useLineupStore";

interface TopBarProps {
  maps: MapSummary[];
  activeMap: MapSummary;
  mode: InteractionMode;
  cameraMode: CameraMode;
  hasActiveSolution: boolean;
  showEdges: boolean;
  showSkybox: boolean;
  showCallouts: boolean;
  onSelectMap: (slug: string) => void;
  onSetMode: (mode: InteractionMode) => void;
  onSetCameraMode: (mode: CameraMode) => void;
  onFocusZone: (zone: "full" | "a" | "mid" | "b") => void;
  onToggleEdges: () => void;
  onToggleSkybox: () => void;
  onToggleCallouts: () => void;
  onShare: () => void;
}

export function TopBar({
  maps,
  activeMap,
  mode,
  cameraMode,
  hasActiveSolution,
  showEdges,
  showSkybox,
  showCallouts,
  onSelectMap,
  onSetMode,
  onSetCameraMode,
  onFocusZone,
  onToggleEdges,
  onToggleSkybox,
  onToggleCallouts,
  onShare,
}: TopBarProps) {
  const bookmarks = MAP_CAMERA_BOOKMARKS[activeMap.slug] || [];

  return (
    <header className="valo-glass pointer-events-auto flex flex-wrap items-center justify-between gap-2 rounded-xl px-3 py-1.5">
      {/* Brand + BETA badge + Official Map Thumbnail Selector */}
      <div className="flex items-center gap-2.5">
        <div className="flex items-center gap-2">
          <div className="valo-cut-corner flex h-8 w-8 items-center justify-center bg-valoRed shadow-[0_0_20px_rgba(255,70,85,0.48)]">
            <Crosshair className="h-4 w-4 text-white" />
          </div>
          <div className="leading-none">
            <div className="flex items-center gap-1.5">
              <span className="text-[13px] font-black tracking-[0.15em] text-valoSand">
                DVALO<span className="text-valoRed">LINEUP</span>
              </span>
              <span className="rounded-[3px] border border-valoRed/50 bg-valoRed/20 px-1.5 py-[1px] font-mono text-[8px] font-black tracking-widest text-rose-200">
                BETA
              </span>
            </div>
            <div className="mt-0.5 font-mono text-[9px] tracking-wider text-slate-400">
              3D PHYSICS SOLVER · v{activeMap.version.replace(/-beta$/, "")}
            </div>
          </div>
        </div>

        <div className="hidden h-6 w-px bg-white/10 sm:block" />

        {/* Map picker styled with official map banner thumbnail */}
        <div className="relative flex items-center overflow-hidden rounded-lg border border-white/15 bg-slate-950/80">
          {activeMap.list_icon_url && (
            /* eslint-disable-next-line @next/next/no-img-element */
            <img
              src={activeMap.list_icon_url}
              alt=""
              className="pointer-events-none absolute inset-0 h-full w-full object-cover opacity-35"
            />
          )}
          <div className="pointer-events-none absolute inset-0 bg-gradient-to-r from-[#0b111a]/85 via-[#0b111a]/45 to-[#0b111a]/85" />
          <select
            value={activeMap.slug}
            onChange={(e) => onSelectMap(e.target.value)}
            aria-label="Select map"
            className="relative z-10 cursor-pointer bg-transparent px-3 py-1.5 text-xs font-extrabold uppercase tracking-wider text-white outline-none"
          >
            {maps.map((m) => (
              <option key={m.slug} value={m.slug} className="bg-slate-950 text-white">
                {m.name} · {m.spot_count} anchors
              </option>
            ))}
          </select>
        </div>

        {/* Site quick-focus camera bookmarks */}
        {bookmarks.length > 0 && (
          <div className="hidden items-center gap-0.5 rounded-lg border border-white/10 bg-slate-950/65 p-0.5 xl:flex">
            {bookmarks.map((bm) => (
              <button
                key={bm.id}
                onClick={() => onFocusZone(bm.id)}
                className="rounded-md px-2 py-1 font-mono text-[10px] font-bold uppercase text-slate-300 transition hover:bg-white/10 hover:text-white"
              >
                {bm.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Interaction Flow segmented control */}
      <div className="flex items-center gap-0.5 rounded-lg border border-white/10 bg-slate-950/75 p-0.5">
        <button
          onClick={() => onSetMode("target-first")}
          className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[10px] font-extrabold uppercase tracking-wider transition ${
            mode === "target-first"
              ? "bg-valoRed text-white shadow-[0_0_12px_rgba(255,70,85,0.4)]"
              : "text-slate-400 hover:text-white"
          }`}
        >
          <Target className="h-3.5 w-3.5" />
          Target First
        </button>
        <button
          onClick={() => onSetMode("stand-first")}
          className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[10px] font-extrabold uppercase tracking-wider transition ${
            mode === "stand-first"
              ? "bg-valoRed text-white shadow-[0_0_12px_rgba(255,70,85,0.4)]"
              : "text-slate-400 hover:text-white"
          }`}
        >
          <MapPin className="h-3.5 w-3.5" />
          Stand First
        </button>
      </div>

      {/* Camera modes + scene toggles + share + admin */}
      <div className="flex items-center gap-1.5">
        <div className="flex items-center gap-0.5 rounded-lg border border-white/10 bg-slate-950/75 p-0.5">
          <button
            onClick={() => onSetCameraMode("orbit")}
            title="Orbit 3D view (Shortcut: 1)"
            className={`flex items-center gap-1 rounded-md px-2 py-1 text-[10px] font-bold uppercase transition ${
              cameraMode === "orbit"
                ? "bg-white/15 text-white"
                : "text-slate-400 hover:text-white"
            }`}
          >
            <Compass className="h-3 w-3" />
            Orbit
          </button>
          <button
            onClick={() => onSetCameraMode("top-down")}
            title="Top-down overview (Shortcut: 2)"
            className={`flex items-center gap-1 rounded-md px-2 py-1 text-[10px] font-bold uppercase transition ${
              cameraMode === "top-down"
                ? "bg-white/15 text-white"
                : "text-slate-400 hover:text-white"
            }`}
          >
            <Grid className="h-3 w-3" />
            Top
          </button>
          <button
            onClick={() => onSetCameraMode("aim")}
            disabled={!hasActiveSolution}
            title="103° HFOV First-Person Aim View (Shortcut: 3)"
            className={`flex items-center gap-1 rounded-md px-2 py-1 text-[10px] font-bold uppercase transition ${
              cameraMode === "aim"
                ? "bg-sky-400 text-slate-950"
                : hasActiveSolution
                ? "text-sky-300 hover:bg-sky-400/15"
                : "cursor-not-allowed text-slate-600"
            }`}
          >
            <Eye className="h-3 w-3" />
            103° Aim
          </button>
        </div>

        <button
          onClick={onToggleCallouts}
          title="Toggle official 3D map callout labels"
          className={`hidden items-center gap-1 rounded-lg border px-2 py-1.5 text-[10px] font-bold uppercase transition sm:flex ${
            showCallouts
              ? "border-valoSand/35 bg-white/10 text-valoSand"
              : "border-white/10 bg-slate-950/60 text-slate-400 hover:text-white"
          }`}
        >
          <Tag className="h-3 w-3" />
          Labels
        </button>

        <button
          onClick={onToggleEdges}
          title="Toggle low-poly architectural outlines"
          className={`hidden rounded-lg border px-2 py-1.5 text-[10px] font-bold uppercase transition md:inline-flex ${
            showEdges
              ? "border-valoSand/35 bg-white/10 text-valoSand"
              : "border-white/10 bg-slate-950/60 text-slate-400 hover:text-white"
          }`}
        >
          Edges
        </button>

        <button
          onClick={onToggleSkybox}
          title="Toggle invisible COL_SKYBOX clip ceiling wireframe"
          className={`hidden items-center gap-1 rounded-lg border px-2 py-1.5 text-[10px] font-bold uppercase transition lg:flex ${
            showSkybox
              ? "border-sky-400/70 bg-sky-500/15 text-sky-200"
              : "border-white/10 bg-slate-950/60 text-slate-400 hover:text-white"
          }`}
        >
          <Box className="h-3 w-3" />
          Skybox
        </button>

        <button
          onClick={onShare}
          disabled={!hasActiveSolution}
          title="Create & copy shareable lineup link"
          className={`flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-[10px] font-bold uppercase transition ${
            hasActiveSolution
              ? "border-valoRed/50 bg-valoRed/15 text-rose-100 hover:bg-valoRed hover:text-white"
              : "cursor-not-allowed border-white/10 bg-slate-950/40 text-slate-600"
          }`}
        >
          <Share2 className="h-3 w-3" />
          <span className="hidden sm:inline">Share</span>
        </button>

        <Link
          href="/admin"
          className="flex items-center gap-1 rounded-lg border border-white/10 bg-slate-950/70 px-2 py-1.5 text-[10px] font-bold uppercase text-slate-300 transition hover:border-white/30 hover:text-white"
        >
          <Settings2 className="h-3 w-3" />
          <span className="hidden sm:inline">Admin</span>
        </Link>
      </div>
    </header>
  );
}
