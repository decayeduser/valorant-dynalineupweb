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
  Target,
} from "lucide-react";
import type { MapSummary } from "@dvalolineup/api-types";
import type { CameraMode, InteractionMode } from "@/store/useLineupStore";

interface TopBarProps {
  maps: MapSummary[];
  activeMapSlug: string;
  mode: InteractionMode;
  cameraMode: CameraMode;
  hasActiveSolution: boolean;
  showEdges: boolean;
  showSkybox: boolean;
  onSelectMap: (slug: string) => void;
  onSetMode: (mode: InteractionMode) => void;
  onSetCameraMode: (mode: CameraMode) => void;
  onToggleEdges: () => void;
  onToggleSkybox: () => void;
  onShare: () => void;
}

export function TopBar({
  maps,
  activeMapSlug,
  mode,
  cameraMode,
  hasActiveSolution,
  showEdges,
  showSkybox,
  onSelectMap,
  onSetMode,
  onSetCameraMode,
  onToggleEdges,
  onToggleSkybox,
  onShare,
}: TopBarProps) {
  return (
    <header className="pointer-events-auto flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-700/75 bg-panel/92 px-3 py-2 shadow-2xl backdrop-blur-md">
      {/* Brand + Map switcher */}
      <div className="flex items-center gap-3">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-md bg-valoRed shadow-[0_0_16px_rgba(255,70,85,0.45)]">
            <Crosshair className="h-4 w-4 text-white" />
          </div>
          <div className="leading-none">
            <div className="text-xs font-black tracking-[0.14em] text-white">
              DVALO<span className="text-valoRed">LINEUP</span>
            </div>
            <div className="mt-0.5 font-mono text-[9px] text-slate-400">
              3D PHYSICS SOLVER
            </div>
          </div>
        </div>

        <div className="h-5 w-px bg-slate-800" />

        <select
          value={activeMapSlug}
          onChange={(e) => onSelectMap(e.target.value)}
          aria-label="Select map"
          className="rounded-lg border border-slate-700 bg-slate-900/90 px-2.5 py-1 text-xs font-semibold text-valoSand outline-none focus:border-valoRed"
        >
          {maps.map((m) => (
            <option key={m.slug} value={m.slug}>
              {m.name} ({m.spot_count} spots)
            </option>
          ))}
        </select>
      </div>

      {/* Interaction Flow segmented control */}
      <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-950/70 p-0.5">
        <button
          onClick={() => onSetMode("target-first")}
          className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11px] font-bold transition ${
            mode === "target-first"
              ? "bg-valoRed text-white shadow"
              : "text-slate-400 hover:text-white"
          }`}
        >
          <Target className="h-3.5 w-3.5" />
          Target First
        </button>
        <button
          onClick={() => onSetMode("stand-first")}
          className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11px] font-bold transition ${
            mode === "stand-first"
              ? "bg-valoRed text-white shadow"
              : "text-slate-400 hover:text-white"
          }`}
        >
          <MapPin className="h-3.5 w-3.5" />
          Stand First
        </button>
      </div>

      {/* Camera modes + scene toggles + share + admin */}
      <div className="flex items-center gap-1.5">
        <div className="flex items-center gap-0.5 rounded-lg border border-slate-800 bg-slate-950/70 p-0.5">
          <button
            onClick={() => onSetCameraMode("orbit")}
            title="Orbit 3D view (Shortcut: 1)"
            className={`flex items-center gap-1 rounded-md px-2 py-1 text-[10px] font-bold uppercase transition ${
              cameraMode === "orbit"
                ? "bg-slate-700 text-white"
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
                ? "bg-slate-700 text-white"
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
                ? "bg-sky-500 text-slate-950"
                : hasActiveSolution
                ? "text-sky-300 hover:bg-sky-500/15"
                : "cursor-not-allowed text-slate-600"
            }`}
          >
            <Eye className="h-3 w-3" />
            103° Aim
          </button>
        </div>

        <button
          onClick={onToggleEdges}
          title="Toggle low-poly architectural outlines"
          className={`rounded-lg border px-2 py-1.5 text-[10px] font-bold uppercase transition ${
            showEdges
              ? "border-slate-500 bg-slate-800 text-white"
              : "border-slate-800 bg-slate-900/70 text-slate-400 hover:text-white"
          }`}
        >
          Edges
        </button>

        <button
          onClick={onToggleSkybox}
          title="Toggle invisible COL_SKYBOX clip ceiling wireframe"
          className={`flex items-center gap-1 rounded-lg border px-2 py-1.5 text-[10px] font-bold uppercase transition ${
            showSkybox
              ? "border-sky-400/70 bg-sky-500/15 text-sky-200"
              : "border-slate-800 bg-slate-900/70 text-slate-400 hover:text-white"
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
              ? "border-slate-600 bg-slate-800 text-valoSand hover:border-valoRed hover:text-white"
              : "cursor-not-allowed border-slate-800 bg-slate-900/40 text-slate-600"
          }`}
        >
          <Share2 className="h-3 w-3" />
          Share
        </button>

        <Link
          href="/admin"
          className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900/80 px-2.5 py-1.5 text-[10px] font-bold uppercase text-slate-300 transition hover:border-slate-500 hover:text-white"
        >
          <Settings2 className="h-3 w-3" />
          Admin
        </Link>
      </div>
    </header>
  );
}
