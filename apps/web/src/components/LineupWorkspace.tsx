"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { AlertCircle, Check, ChevronRight, Loader2, RefreshCw } from "lucide-react";
import type { Vec3 } from "@dvalolineup/api-types";
import { AgentSelector } from "@/components/AgentSelector";
import { AimViewOverlay } from "@/components/AimViewOverlay";
import { Minimap2D } from "@/components/Minimap2D";
import { Scene3D } from "@/components/Scene3D";
import { SolutionPanel } from "@/components/SolutionPanel";
import { TopBar } from "@/components/TopBar";
import { BASE_PATH, SOLVER_BASE_URL, solverApi } from "@/lib/api";
import { type CameraMode, type InteractionMode, useLineupStore } from "@/store/useLineupStore";

export function LineupWorkspace() {
  const searchParams = useSearchParams();
  const [toast, setToast] = useState<string | null>(null);
  const [initialized, setInitialized] = useState(false);
  const [agentsOpen, setAgentsOpen] = useState(true);
  const [localPanoUrl, setLocalPanoUrl] = useState<string | null>(null);
  const [panoOpacity, setPanoOpacity] = useState(0.85);
  const [panoYawOverride, setPanoYawOverride] = useState<number | null>(null);

  const store = useLineupStore();
  const activeAgent = store.getActiveAgent();
  const activeAbility = store.getActiveAbility();
  const activeSolution = store.getActiveSolution();
  const selectedSpot =
    store.activeMapDetail?.standing_spots.find((s) => s.id === store.selectedSpotId) || null;
  const effectivePanoUrl = localPanoUrl || selectedSpot?.panorama_url || null;
  const effectivePanoYaw = panoYawOverride ?? selectedSpot?.panorama_yaw_offset_deg ?? 0;

  useEffect(() => {
    setPanoYawOverride(null);
  }, [store.selectedSpotId]);

  useEffect(() => {
    return () => {
      if (localPanoUrl && localPanoUrl.startsWith("blob:")) {
        URL.revokeObjectURL(localPanoUrl);
      }
    };
  }, [localPanoUrl]);

  const handleLoadLocalPanorama = (file: File) => {
    if (localPanoUrl && localPanoUrl.startsWith("blob:")) {
      URL.revokeObjectURL(localPanoUrl);
    }
    setLocalPanoUrl(URL.createObjectURL(file));
    setPanoOpacity(0.85);
  };

  const handleClearLocalPanorama = () => {
    if (localPanoUrl && localPanoUrl.startsWith("blob:")) {
      URL.revokeObjectURL(localPanoUrl);
    }
    setLocalPanoUrl(null);
  };

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 3200);
  }, []);

  // Hydrate catalog + URL query params on mount
  useEffect(() => {
    if (initialized) return;
    setInitialized(true);
    if (typeof window !== "undefined" && window.innerWidth < 900) {
      setAgentsOpen(false);
    }
    const map = searchParams.get("map");
    const ability = searchParams.get("ability");
    const spot = searchParams.get("spot");
    const rawMode = searchParams.get("mode");
    const mode: InteractionMode | null =
      rawMode === "stand-first" || rawMode === "target-first" ? rawMode : null;
    const rawCam = searchParams.get("cam");
    const camera: CameraMode | null =
      rawCam === "aim" || rawCam === "top-down" || rawCam === "orbit" ? rawCam : null;

    const tx = parseFloat(searchParams.get("tx") || "");
    const ty = parseFloat(searchParams.get("ty") || "");
    const tz = parseFloat(searchParams.get("tz") || "");
    const target: Vec3 | null =
      Number.isFinite(tx) && Number.isFinite(ty) && Number.isFinite(tz) ? [tx, ty, tz] : null;

    void store.initCatalog({ map, ability, spot, mode, target, camera });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialized]);

  // Keep browser URL synced with active selection (preserves GitHub Pages basePath)
  useEffect(() => {
    if (!store.activeMapDetail) return;
    const params = new URLSearchParams();
    params.set("map", store.activeMapDetail.map.slug);
    params.set("ability", store.activeAbilityId);
    params.set("mode", store.mode);
    if (store.selectedSpotId) params.set("spot", store.selectedSpotId);
    if (store.selectedTarget) {
      params.set("tx", store.selectedTarget[0].toFixed(2));
      params.set("ty", store.selectedTarget[1].toFixed(2));
      params.set("tz", store.selectedTarget[2].toFixed(2));
    }
    if (store.cameraMode !== "orbit") params.set("cam", store.cameraMode);
    const qs = params.toString();
    const rootPath = `${BASE_PATH}/`;
    window.history.replaceState(null, "", qs ? `${rootPath}?${qs}` : rootPath);
  }, [
    store.activeMapDetail,
    store.activeAbilityId,
    store.mode,
    store.selectedSpotId,
    store.selectedTarget,
    store.cameraMode,
  ]);

  // Keyboard shortcuts: 1 = Orbit, 2 = Top-Down, 3 = Aim View, Esc = Exit Aim View
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLSelectElement ||
        e.target instanceof HTMLTextAreaElement
      ) {
        return;
      }
      if (e.key === "Escape" && store.cameraMode === "aim") {
        store.setCameraMode("orbit");
      } else if (e.key === "1") {
        store.setCameraMode("orbit");
      } else if (e.key === "2") {
        store.setCameraMode("top-down");
      } else if (e.key === "3" && activeSolution) {
        store.setCameraMode("aim");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [store, activeSolution]);

  const handleShare = async () => {
    if (!store.activeMapDetail || !store.selectedTarget || !activeSolution) return;
    const fallbackUrl = window.location.href;
    try {
      const saved = await solverApi.createSavedLineup({
        map_slug: store.activeMapDetail.map.slug,
        ability_id: store.activeAbilityId,
        standing_spot_id: activeSolution.standing_spot_id,
        target: store.selectedTarget,
        solution: activeSolution,
        label: `${activeAbility?.name || store.activeAbilityId} from ${activeSolution.standing_spot_label}`,
      });
      const shortPath = `${BASE_PATH}/l/?c=${encodeURIComponent(saved.short_code)}`;
      const shortUrl = `${window.location.origin}${shortPath}`;
      await navigator.clipboard.writeText(shortUrl);
      showToast(`Copied short link: /l/?c=${saved.short_code}`);
    } catch {
      try {
        await navigator.clipboard.writeText(fallbackUrl);
        showToast("Copied lineup URL to clipboard");
      } catch {
        showToast("Lineup URL updated in browser address bar");
      }
    }
  };

  if (store.catalogError && !store.activeMapDetail) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-obsidian p-6">
        <div className="valo-glass max-w-md rounded-2xl border-rose-500/40 p-6">
          <div className="flex items-center gap-2.5 text-rose-400">
            <AlertCircle className="h-5 w-5" />
            <h1 className="text-sm font-black uppercase tracking-wider">
              Solver Server Unreachable
            </h1>
          </div>
          <p className="mt-2.5 text-xs leading-relaxed text-slate-300">
            {store.catalogError}
          </p>
          <p className="mt-2 rounded-lg bg-slate-950/80 p-2.5 font-mono text-[11px] text-slate-400">
            API endpoint: <span className="text-sky-300">{SOLVER_BASE_URL}</span>
          </p>
          <button
            onClick={() => void store.initCatalog()}
            className="valo-cut-corner mt-4 flex w-full items-center justify-center gap-2 bg-valoRed px-4 py-2 text-xs font-black uppercase tracking-wider text-white hover:bg-rose-500"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Retry Connection
          </button>
        </div>
      </div>
    );
  }

  if (!store.activeMapDetail) {
    return (
      <div className="flex h-screen w-screen flex-col items-center justify-center gap-3 bg-obsidian">
        <Loader2 className="h-8 w-8 animate-spin text-valoRed" />
        <div className="flex items-center gap-2 font-mono text-xs font-bold uppercase tracking-widest text-valoSand">
          DVALOLINEUP
          <span className="rounded border border-valoRed/50 bg-valoRed/20 px-1.5 py-0.5 text-[9px] text-rose-200">
            BETA
          </span>
        </div>
        <span className="font-mono text-[11px] text-slate-400">
          Connecting to Rust 3D physics solver...
        </span>
      </div>
    );
  }

  return (
    <main className="relative h-screen w-screen overflow-hidden bg-obsidian">
      {/* Full-bleed 3D Canvas */}
      <Scene3D
        mapDetail={store.activeMapDetail}
        cameraMode={store.cameraMode}
        cameraFocus={store.cameraFocus}
        showEdges={store.showEdges}
        showSkybox={store.showSkybox}
        showCallouts={store.showCallouts}
        showAllArcs={store.showAllArcs}
        selectedTarget={store.selectedTarget}
        selectedTargetNormal={store.selectedTargetNormal}
        selectedSpotId={store.selectedSpotId}
        hoveredSpotId={store.hoveredSpotId}
        targetSummaries={store.targetSummaries}
        spotSolutions={store.spotSolutions}
        activeSolution={activeSolution}
        effectRadius={activeAbility?.config.effect_radius ?? 4.0}
        yawDeltaDeg={store.yawDeltaDeg}
        pitchDeltaDeg={store.pitchDeltaDeg}
        simPreview={store.simPreview}
        panoramaUrl={effectivePanoUrl}
        panoramaOpacity={panoOpacity}
        panoramaYawOffsetDeg={effectivePanoYaw}
        onSurfaceClick={(pt, normal) => void store.setTarget(pt, normal)}
        onSpotClick={(id) => void store.selectSpot(id)}
        onSpotHover={(id) => store.setHoveredSpotId(id)}
      />

      {/* First-Person 103° FOV Aim Overlay */}
      {store.cameraMode === "aim" && activeSolution && (
        <AimViewOverlay
          solution={activeSolution}
          spot={selectedSpot}
          agent={activeAgent}
          ability={activeAbility}
          yawDeltaDeg={store.yawDeltaDeg}
          pitchDeltaDeg={store.pitchDeltaDeg}
          simPreview={store.simPreview}
          simulating={store.simulating}
          panoramaUrl={effectivePanoUrl}
          panoramaOpacity={panoOpacity}
          panoramaYawOffsetDeg={effectivePanoYaw}
          onChangeDelta={(y, p) => void store.setAimMicroAdjust(y, p)}
          onResetDelta={() => store.resetAimMicroAdjust()}
          onLoadLocalPanorama={handleLoadLocalPanorama}
          onClearLocalPanorama={handleClearLocalPanorama}
          onChangePanoramaOpacity={setPanoOpacity}
          onChangePanoramaYawOffset={setPanoYawOverride}
          onExit={() => store.setCameraMode("orbit")}
        />
      )}

      {/* Standard Orbit / Top-Down Tactical HUD */}
      {store.cameraMode !== "aim" && (
        <>
          <div className="pointer-events-none fixed inset-x-3 top-3 z-20">
            <TopBar
              maps={store.maps}
              activeMap={store.activeMapDetail.map}
              mode={store.mode}
              cameraMode={store.cameraMode}
              hasActiveSolution={Boolean(activeSolution)}
              showEdges={store.showEdges}
              showSkybox={store.showSkybox}
              showCallouts={store.showCallouts}
              onSelectMap={(slug) => void store.selectMap(slug)}
              onSetMode={(m) => store.setMode(m)}
              onSetCameraMode={(c) => store.setCameraMode(c)}
              onFocusZone={(z) => store.focusZone(z)}
              onToggleEdges={() => store.toggleEdges()}
              onToggleSkybox={() => store.toggleSkybox()}
              onToggleCallouts={() => store.toggleCallouts()}
              onShare={() => void handleShare()}
            />
          </div>

          {/* Left Collapsible Agent & Filter Drawer (works on desktop & mobile!) */}
          <div className="fixed left-3 top-[4.55rem] z-20">
            {agentsOpen ? (
              <AgentSelector
                mapSlug={store.activeMapDetail.map.slug}
                agents={store.agents}
                activeAgentSlug={store.activeAgentSlug}
                activeAbilityId={store.activeAbilityId}
                filters={store.filters}
                lastSolveMs={store.lastSolveMs}
                lastSolveCached={store.lastSolveCached}
                solving={store.solving}
                onSelectAgent={(slug) => store.selectAgent(slug)}
                onSelectAbility={(id) => store.selectAbility(id)}
                onUpdateFilters={(patch) => store.updateFilters(patch)}
                onPickPreset={(pos) => void store.setTarget(pos, [0, 1, 0])}
                onCollapse={() => setAgentsOpen(false)}
              />
            ) : (
              <button
                onClick={() => setAgentsOpen(true)}
                className="valo-glass flex items-center gap-2 rounded-xl px-2.5 py-2 transition hover:border-valoRed/70"
              >
                {activeAgent?.icon_url && (
                  /* eslint-disable-next-line @next/next/no-img-element */
                  <img
                    src={activeAgent.icon_url}
                    alt={activeAgent.name}
                    className="h-8 w-8 rounded-lg border border-white/20 object-cover"
                  />
                )}
                <div className="text-left leading-tight">
                  <div className="text-[11px] font-black uppercase text-white">
                    {activeAgent?.name || "Agents"}
                  </div>
                  <div className="font-mono text-[9px] text-slate-400">
                    {activeAbility?.name || "Select"}
                  </div>
                </div>
                <ChevronRight className="h-4 w-4 text-slate-300" />
              </button>
            )}
          </div>

          {/* Right Ranked Solution Drawer */}
          <div className="fixed right-3 top-[4.55rem] z-20">
            <SolutionPanel
              mode={store.mode}
              activeAgent={activeAgent}
              activeAbility={activeAbility}
              spots={store.activeMapDetail.standing_spots}
              selectedTarget={store.selectedTarget}
              selectedSpotId={store.selectedSpotId}
              targetSummaries={store.targetSummaries}
              spotSolutions={store.spotSolutions}
              selectedSolutionId={store.selectedSolutionId}
              blockReason={store.blockReason}
              blockDetail={store.blockDetail}
              solving={store.solving}
              solveError={store.solveError}
              showAllArcs={store.showAllArcs}
              onToggleShowAllArcs={() => store.toggleShowAllArcs()}
              onSelectSpot={(id) => void store.selectSpot(id)}
              onSelectSolution={(id) => store.selectSolution(id)}
              onOpenAimView={(id) => {
                store.selectSolution(id);
                store.setCameraMode("aim");
              }}
              onShare={() => void handleShare()}
              onClear={() => store.clearSelection()}
            />
          </div>

          {/* Bottom-Right Official Synced 2D Radar Minimap */}
          <div className="fixed bottom-3 right-3 z-20">
            <Minimap2D
              mapDetail={store.activeMapDetail}
              selectedTarget={store.selectedTarget}
              selectedSpotId={store.selectedSpotId}
              targetSummaries={store.targetSummaries}
              activeSolution={activeSolution}
              effectRadius={activeAbility?.config.effect_radius ?? 4.0}
              visible={store.showMinimap}
              onToggle={() => store.toggleMinimap()}
              onClickTarget={(pos) => void store.setTarget(pos, [0, 1, 0])}
              onSelectSpot={(id) => void store.selectSpot(id)}
            />
          </div>

          {/* Legend + Riot Legal Jibber Jabber disclaimer */}
          <div className="pointer-events-none fixed bottom-3 left-1/2 z-10 hidden -translate-x-1/2 flex-col items-center gap-1 lg:flex">
            <div className="valo-glass flex items-center gap-3 rounded-full px-3.5 py-1 font-mono text-[10px] text-slate-200">
              <span className="flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-sky-400" /> Direct (0B)
              </span>
              <span className="flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-indigo-400" /> 1 Bounce
              </span>
              <span className="flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-amber-400" /> 2 Bounces
              </span>
              <span className="flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-valoRed" /> Selected / Target
              </span>
            </div>
            <div className="text-[9px] text-slate-400/80">
              BETA · Unofficial fan project — not endorsed by or affiliated with Riot Games. Icons &amp; radar via valorant-api.com. Physics estimated until calibrated.
            </div>
          </div>
        </>
      )}

      {/* Share toast notification */}
      {toast && (
        <div className="fixed bottom-6 left-1/2 z-50 flex -translate-x-1/2 items-center gap-2 rounded-lg border border-emerald-400/50 bg-[#0d1822]/95 px-4 py-2 text-xs font-semibold text-emerald-200 shadow-2xl backdrop-blur">
          <Check className="h-3.5 w-3.5 text-emerald-400" />
          {toast}
        </div>
      )}
    </main>
  );
}
