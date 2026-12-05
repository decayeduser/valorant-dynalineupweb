"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  CheckCircle2,
  FlaskConical,
  KeyRound,
  MapPin,
  Plus,
  RefreshCw,
  Save,
  Sliders,
  Trash2,
} from "lucide-react";
import type {
  Ability,
  AgentWithAbilities,
  CalibrationFitResult,
  CalibrationSample,
  CalibrationStatus,
  MapDetail,
  MapSummary,
  Side,
  StandingSpot,
  ThrowType,
  Vec3,
} from "@dvalolineup/api-types";
import { Scene3D } from "@/components/Scene3D";
import { solverApi } from "@/lib/api";

type AdminTab = "spots" | "physics" | "calibration";

export default function AdminPage() {
  const [tokenInput, setTokenInput] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [storeBackend, setStoreBackend] = useState<string>("");
  const [authError, setAuthError] = useState<string | null>(null);
  const [tab, setTab] = useState<AdminTab>("spots");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const [maps, setMaps] = useState<MapSummary[]>([]);
  const [mapDetail, setMapDetail] = useState<MapDetail | null>(null);
  const [agents, setAgents] = useState<AgentWithAbilities[]>([]);

  // Spot editor state
  const [editingSpotId, setEditingSpotId] = useState<string | undefined>(undefined);
  const [spotSlug, setSpotSlug] = useState("");
  const [spotLabel, setSpotLabel] = useState("");
  const [spotZone, setSpotZone] = useState("A Site");
  const [spotSide, setSpotSide] = useState<Side>("attack");
  const [spotPos, setSpotPos] = useState<Vec3>([0, 0, 0]);
  const [spotEyeStand, setSpotEyeStand] = useState(1.5);
  const [spotEyeCrouch, setSpotEyeCrouch] = useState(1.05);
  const [spotSupportsJump, setSpotSupportsJump] = useState(true);
  const [spotNotes, setSpotNotes] = useState("");
  const [spotPanoUrl, setSpotPanoUrl] = useState("");
  const [spotPanoYaw, setSpotPanoYaw] = useState(0);

  // Physics profile editor state
  const allAbilities = useMemo(
    () => agents.flatMap((a) => a.abilities.map((ab) => ({ agent: a.name, ability: ab }))),
    [agents]
  );
  const [selectedAbilityId, setSelectedAbilityId] = useState("sova-recon-bolt");
  const [draftSpeeds, setDraftSpeeds] = useState("");
  const [draftGravity, setDraftGravity] = useState(14.2);
  const [draftDrag, setDraftDrag] = useState(0);
  const [draftMaxBounces, setDraftMaxBounces] = useState(2);
  const [draftRestitution, setDraftRestitution] = useState(0.96);
  const [draftFriction, setDraftFriction] = useState(0.02);
  const [draftFloorNy, setDraftFloorNy] = useState(1.1);
  const [draftMaxTime, setDraftMaxTime] = useState(12.0);
  const [draftJumpVz, setDraftJumpVz] = useState(4.2);
  const [draftRunVfwd, setDraftRunVfwd] = useState(2.4);
  const [draftStatus, setDraftStatus] = useState<CalibrationStatus>("estimated");
  const [draftPatch, setDraftPatch] = useState("9.10");

  // Calibration lab state
  const [samples, setSamples] = useState<CalibrationSample[]>([]);
  const [calSpotId, setCalSpotId] = useState("");
  const [calCharge, setCalCharge] = useState(0);
  const [calBounces, setCalBounces] = useState(0);
  const [calThrowType, setCalThrowType] = useState<ThrowType>("standing");
  const [calYaw, setCalYaw] = useState(0);
  const [calPitch, setCalPitch] = useState(25);
  const [calLand, setCalLand] = useState<Vec3>([0, 0, 0]);
  const [calNotes, setCalNotes] = useState("");
  const [fitResult, setFitResult] = useState<CalibrationFitResult | null>(null);

  const flash = useCallback((msg: string) => {
    setStatusMsg(msg);
    setTimeout(() => setStatusMsg((cur) => (cur === msg ? null : cur)), 4000);
  }, []);

  const loadAbilityDraft = useCallback((ab: Ability) => {
    setDraftSpeeds(ab.config.charge_speeds.join(", "));
    setDraftGravity(ab.config.gravity);
    setDraftDrag(ab.config.linear_drag);
    setDraftMaxBounces(ab.config.max_bounces);
    setDraftRestitution(ab.config.restitution);
    setDraftFriction(ab.config.bounce_friction);
    setDraftFloorNy(ab.config.floor_detonate_min_ny);
    setDraftMaxTime(ab.config.max_flight_time);
    setDraftJumpVz(ab.config.jump_throw_vz);
    setDraftRunVfwd(ab.config.run_throw_v_fwd);
    setDraftStatus(ab.calibration_status);
    setDraftPatch(ab.patch_version);
  }, []);

  const loadData = useCallback(
    async (adminTok: string, targetSlug?: string) => {
      const [mList, aList] = await Promise.all([
        solverApi.listMaps(),
        solverApi.listAgents(),
      ]);
      setMaps(mList);
      setAgents(aList);
      const slug = targetSlug || mList[0]?.slug || "ascent";
      const detail = await solverApi.getMapDetail(slug);
      setMapDetail(detail);
      if (detail.standing_spots[0] && !calSpotId) {
        setCalSpotId(detail.standing_spots[0].id);
      }
      const flat = aList.flatMap((a) => a.abilities);
      const activeAb = flat.find((ab) => ab.id === selectedAbilityId) || flat[0];
      if (activeAb) {
        setSelectedAbilityId(activeAb.id);
        loadAbilityDraft(activeAb);
        const sList = await solverApi.adminListSamples(adminTok, activeAb.id);
        setSamples(sList);
      }
    },
    [calSpotId, loadAbilityDraft, selectedAbilityId]
  );

  const verifyAndLogin = useCallback(
    async (candidate: string) => {
      setAuthError(null);
      try {
        const res = await solverApi.adminVerify(candidate);
        setToken(candidate);
        setStoreBackend(res.store);
        sessionStorage.setItem("dvalo_admin_token", candidate);
        await loadData(candidate);
      } catch (err) {
        setAuthError(err instanceof Error ? err.message : "Invalid admin token.");
      }
    },
    [loadData]
  );

  useEffect(() => {
    const saved = sessionStorage.getItem("dvalo_admin_token");
    if (saved) {
      setTokenInput(saved);
      void verifyAndLogin(saved);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selectSpotToEdit = (spot: StandingSpot) => {
    setEditingSpotId(spot.id);
    setSpotSlug(spot.slug);
    setSpotLabel(spot.label);
    setSpotZone(spot.zone);
    setSpotSide(spot.side);
    setSpotPos([...spot.position] as Vec3);
    setSpotEyeStand(spot.eye_height_stand);
    setSpotEyeCrouch(spot.eye_height_crouch);
    setSpotSupportsJump(spot.supports_jump);
    setSpotNotes(spot.notes);
    setSpotPanoUrl(spot.panorama_url || "");
    setSpotPanoYaw(spot.panorama_yaw_offset_deg || 0);
  };

  const resetSpotForm = (pos?: Vec3) => {
    setEditingSpotId(undefined);
    setSpotSlug("");
    setSpotLabel("");
    setSpotZone("A Site");
    setSpotSide("attack");
    setSpotPos(pos || [0, 0, 0]);
    setSpotEyeStand(mapDetail?.map.default_eye_height_stand ?? 1.5);
    setSpotEyeCrouch(mapDetail?.map.default_eye_height_crouch ?? 1.05);
    setSpotSupportsJump(true);
    setSpotNotes("");
    setSpotPanoUrl("");
    setSpotPanoYaw(0);
  };

  const handleSaveSpot = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !mapDetail) return;
    try {
      const slugClean =
        spotSlug.trim() ||
        spotLabel
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-|-$/g, "");
      await solverApi.adminUpsertSpot(token, {
        id: editingSpotId,
        map_slug: mapDetail.map.slug,
        slug: slugClean,
        label: spotLabel.trim(),
        zone: spotZone.trim() || "General",
        side: spotSide,
        position: spotPos,
        eye_height_stand: spotEyeStand,
        eye_height_crouch: spotEyeCrouch,
        supports_jump: spotSupportsJump,
        notes: spotNotes,
        panorama_url: spotPanoUrl.trim() || null,
        panorama_yaw_offset_deg: spotPanoYaw,
      });
      const updated = await solverApi.getMapDetail(mapDetail.map.slug);
      setMapDetail(updated);
      flash(`Saved standing spot "${spotLabel.trim()}" (solver cache invalidated)`);
    } catch (err) {
      flash(`Error: ${err instanceof Error ? err.message : "Failed saving spot"}`);
    }
  };

  const handleDeleteSpot = async (id: string) => {
    if (!token || !mapDetail) return;
    try {
      await solverApi.adminDeleteSpot(token, id);
      const updated = await solverApi.getMapDetail(mapDetail.map.slug);
      setMapDetail(updated);
      if (editingSpotId === id) resetSpotForm();
      flash(`Deleted spot ${id}`);
    } catch (err) {
      flash(`Error: ${err instanceof Error ? err.message : "Failed deleting spot"}`);
    }
  };

  const handleSaveAbility = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token) return;
    const current = allAbilities.find((x) => x.ability.id === selectedAbilityId)?.ability;
    if (!current) return;
    const parsedSpeeds = draftSpeeds
      .split(",")
      .map((s) => parseFloat(s.trim()))
      .filter((n) => Number.isFinite(n));
    try {
      const updated = await solverApi.adminUpdateAbility(token, current.id, {
        config: {
          ...current.config,
          charge_speeds: parsedSpeeds,
          gravity: draftGravity,
          linear_drag: draftDrag,
          max_bounces: draftMaxBounces,
          restitution: draftRestitution,
          bounce_friction: draftFriction,
          floor_detonate_min_ny: draftFloorNy,
          max_flight_time: draftMaxTime,
          jump_throw_vz: draftJumpVz,
          run_throw_v_fwd: draftRunVfwd,
        },
        calibration_status: draftStatus,
        patch_version: draftPatch,
      });
      await loadData(token, mapDetail?.map.slug);
      loadAbilityDraft(updated);
      flash(`Updated physics profile for ${updated.name}`);
    } catch (err) {
      flash(`Error: ${err instanceof Error ? err.message : "Update failed"}`);
    }
  };

  const handleAddSample = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !mapDetail || !calSpotId) return;
    try {
      await solverApi.adminCreateSample(token, {
        map_slug: mapDetail.map.slug,
        ability_id: selectedAbilityId,
        standing_spot_id: calSpotId,
        charge_level: calCharge,
        bounces: calBounces,
        throw_type: calThrowType,
        yaw_deg: calYaw,
        pitch_deg: calPitch,
        actual_landing: calLand,
        notes: calNotes,
      });
      setSamples(await solverApi.adminListSamples(token, selectedAbilityId));
      setCalNotes("");
      flash("Recorded in-game calibration throw sample");
    } catch (err) {
      flash(`Error: ${err instanceof Error ? err.message : "Failed creating sample"}`);
    }
  };

  const handleRunFit = async (apply: boolean) => {
    if (!token) return;
    try {
      const res = await solverApi.adminFitCalibration(token, {
        ability_id: selectedAbilityId,
        apply,
      });
      setFitResult(res);
      if (apply) {
        await loadData(token, mapDetail?.map.slug);
        flash(
          `Applied calibrated profile — RMSE ${res.rmse_before_m.toFixed(3)}m → ${res.rmse_after_m.toFixed(3)}m`
        );
      } else {
        flash(`Preview fit ready — RMSE ${res.rmse_before_m.toFixed(3)}m → ${res.rmse_after_m.toFixed(3)}m`);
      }
    } catch (err) {
      flash(`Error: ${err instanceof Error ? err.message : "Fit failed"}`);
    }
  };

  const handleReloadMaps = async () => {
    if (!token) return;
    try {
      const res = await solverApi.adminReloadMaps(token);
      await loadData(token, mapDetail?.map.slug);
      const summary = res.reloaded_maps
        .map((m) => `${m} (${res.triangle_counts[m]} tris / ${res.plane_counts[m]} planes)`)
        .join(", ");
      flash(`Hot-reloaded maps: ${summary}`);
    } catch (err) {
      flash(`Error: ${err instanceof Error ? err.message : "Reload failed"}`);
    }
  };

  if (!token) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-obsidian p-6">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void verifyAndLogin(tokenInput.trim());
          }}
          className="w-full max-w-sm rounded-2xl border border-slate-700/80 bg-panel p-6 shadow-2xl"
        >
          <div className="flex items-center gap-2 text-valoRed">
            <KeyRound className="h-5 w-5" />
            <h1 className="text-sm font-black uppercase tracking-widest text-white">
              Admin &amp; Calibration Lab
            </h1>
          </div>
          <p className="mt-2 text-xs text-slate-400">
            Enter your Rust solver <code>ADMIN_TOKEN</code> to manage standing spots, swap map
            bundles, and fit ability physics constants.
          </p>
          <input
            type="password"
            value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)}
            placeholder="Bearer token..."
            required
            className="mt-4 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 font-mono text-xs text-white outline-none focus:border-valoRed"
          />
          {authError && (
            <div className="mt-2 text-xs text-rose-400">{authError}</div>
          )}
          <button
            type="submit"
            className="mt-4 w-full rounded-lg bg-valoRed px-4 py-2 text-xs font-bold uppercase tracking-wider text-white transition hover:bg-rose-500"
          >
            Unlock Lab
          </button>
          <Link
            href="/"
            className="mt-3 flex items-center justify-center gap-1.5 text-xs text-slate-400 hover:text-white"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to 3D Calculator
          </Link>
        </form>
      </div>
    );
  }

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-obsidian text-valoSand">
      {/* Header */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-panel px-4 py-2.5">
        <div className="flex items-center gap-3">
          <Link
            href="/"
            className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-semibold text-slate-200 hover:border-slate-500"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Calculator
          </Link>
          <div>
            <h1 className="text-xs font-black uppercase tracking-widest text-white">
              Admin &amp; Calibration Lab
            </h1>
            <p className="font-mono text-[10px] text-slate-400">
              Store backend: <span className="text-emerald-300">{storeBackend}</span>
            </p>
          </div>
        </div>

        <div className="flex items-center gap-1 rounded-lg bg-slate-950 p-1">
          {[
            { id: "spots" as const, label: "3D Spot Editor", icon: MapPin },
            { id: "physics" as const, label: "Physics Profiles", icon: Sliders },
            { id: "calibration" as const, label: "Calibration Lab", icon: FlaskConical },
          ].map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => setTab(id)}
              className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-bold transition ${
                tab === id
                  ? "bg-valoRed text-white"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <select
            value={mapDetail?.map.slug || ""}
            onChange={(e) => void loadData(token, e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-semibold"
          >
            {maps.map((m) => (
              <option key={m.slug} value={m.slug}>
                {m.name}
              </option>
            ))}
          </select>
          <button
            onClick={() => void handleReloadMaps()}
            className="flex items-center gap-1.5 rounded-lg border border-sky-500/50 bg-sky-500/15 px-3 py-1.5 text-xs font-bold text-sky-200 hover:bg-sky-500/25"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Reload GLBs
          </button>
        </div>
      </header>

      {statusMsg && (
        <div className="flex items-center gap-2 border-b border-emerald-500/30 bg-emerald-500/10 px-4 py-1.5 font-mono text-xs text-emerald-200">
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
          {statusMsg}
        </div>
      )}

      {/* Tab 1: Interactive 3D Spot Editor */}
      {tab === "spots" && mapDetail && (
        <div className="grid flex-1 grid-cols-1 overflow-hidden lg:grid-cols-[1fr_390px]">
          <div className="relative h-full w-full">
            <Scene3D
              mapDetail={mapDetail}
              cameraMode="orbit"
              showEdges={true}
              showSkybox={false}
              showAllArcs={false}
              selectedTarget={spotPos}
              selectedTargetNormal={[0, 1, 0]}
              selectedSpotId={editingSpotId || null}
              hoveredSpotId={null}
              targetSummaries={[]}
              spotSolutions={[]}
              activeSolution={null}
              effectRadius={0.8}
              yawDeltaDeg={0}
              pitchDeltaDeg={0}
              simPreview={null}
              adminPlacementMode={true}
              onSurfaceClick={(pt) => {
                setSpotPos([
                  Math.round(pt[0] * 100) / 100,
                  Math.round(pt[1] * 100) / 100,
                  Math.round(pt[2] * 100) / 100,
                ]);
              }}
              onSpotClick={(id) => {
                const found = mapDetail.standing_spots.find((s) => s.id === id);
                if (found) selectSpotToEdit(found);
              }}
              onSpotHover={() => {}}
            />
            <div className="pointer-events-none absolute left-3 top-3 rounded-lg border border-slate-700 bg-panel/90 px-3 py-1.5 font-mono text-[11px] text-slate-200">
              Click any floor in 3D to set anchor coordinates · Click pin to edit
            </div>
          </div>

          <div className="flex flex-col overflow-y-auto border-l border-slate-800 bg-panel p-4">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-bold uppercase tracking-wider text-white">
                {editingSpotId ? "Edit Standing Spot" : "New Standing Spot"}
              </h2>
              <button
                onClick={() => resetSpotForm()}
                className="flex items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[10px] font-bold text-slate-300 hover:text-white"
              >
                <Plus className="h-3 w-3" />
                New
              </button>
            </div>

            <form onSubmit={handleSaveSpot} className="mt-3 space-y-2.5 text-xs">
              <div>
                <label className="text-[10px] uppercase text-slate-400">Label</label>
                <input
                  value={spotLabel}
                  onChange={(e) => setSpotLabel(e.target.value)}
                  required
                  placeholder="e.g. A Main Orb Corner"
                  className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="text-[10px] uppercase text-slate-400">Slug</label>
                  <input
                    value={spotSlug}
                    onChange={(e) => setSpotSlug(e.target.value)}
                    placeholder="auto-from-label"
                    className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono"
                  />
                </div>
                <div>
                  <label className="text-[10px] uppercase text-slate-400">Zone</label>
                  <input
                    value={spotZone}
                    onChange={(e) => setSpotZone(e.target.value)}
                    className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5"
                  />
                </div>
              </div>
              <div className="grid grid-cols-3 gap-2 font-mono">
                {(["X", "Y", "Z"] as const).map((axis, idx) => (
                  <div key={axis}>
                    <label className="text-[10px] text-slate-400">{axis} (m)</label>
                    <input
                      type="number"
                      step="0.05"
                      value={spotPos[idx]}
                      onChange={(e) => {
                        const next: Vec3 = [...spotPos] as Vec3;
                        next[idx] = parseFloat(e.target.value) || 0;
                        setSpotPos(next);
                      }}
                      className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1"
                    />
                  </div>
                ))}
              </div>
              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label className="text-[10px] uppercase text-slate-400">Side</label>
                  <select
                    value={spotSide}
                    onChange={(e) => setSpotSide(e.target.value as Side)}
                    className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5"
                  >
                    <option value="attack">Attack</option>
                    <option value="defense">Defense</option>
                    <option value="both">Both</option>
                  </select>
                </div>
                <div>
                  <label className="text-[10px] text-slate-400">Eye Stand</label>
                  <input
                    type="number"
                    step="0.05"
                    value={spotEyeStand}
                    onChange={(e) => setSpotEyeStand(parseFloat(e.target.value) || 1.5)}
                    className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono"
                  />
                </div>
                <div>
                  <label className="text-[10px] text-slate-400">Eye Crouch</label>
                  <input
                    type="number"
                    step="0.05"
                    value={spotEyeCrouch}
                    onChange={(e) => setSpotEyeCrouch(parseFloat(e.target.value) || 1.05)}
                    className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono"
                  />
                </div>
              </div>
              <label className="flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={spotSupportsJump}
                  onChange={(e) => setSpotSupportsJump(e.target.checked)}
                  className="accent-valoRed"
                />
                Supports Jump-Throw (no low ceiling directly overhead)
              </label>
              <div>
                <label className="text-[10px] uppercase text-slate-400">Positioning Note</label>
                <textarea
                  rows={2}
                  value={spotNotes}
                  onChange={(e) => setSpotNotes(e.target.value)}
                  placeholder="Describe the exact wall/crate corner to wedge into..."
                  className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5"
                />
              </div>
              <div className="grid grid-cols-[1fr_92px] gap-2">
                <div>
                  <label className="text-[10px] uppercase text-slate-400">360° Panorama URL</label>
                  <input
                    value={spotPanoUrl}
                    onChange={(e) => setSpotPanoUrl(e.target.value)}
                    placeholder="https://.../spot-360.jpg"
                    className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono text-[11px]"
                  />
                </div>
                <div>
                  <label className="text-[10px] text-slate-400">Yaw (°)</label>
                  <input
                    type="number"
                    step="0.5"
                    value={spotPanoYaw}
                    onChange={(e) => setSpotPanoYaw(parseFloat(e.target.value) || 0)}
                    className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono"
                  />
                </div>
              </div>
              <div className="flex gap-2">
                <button
                  type="submit"
                  className="flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-valoRed px-3 py-2 font-bold uppercase tracking-wider text-white hover:bg-rose-500"
                >
                  <Save className="h-3.5 w-3.5" />
                  Save Spot
                </button>
                {editingSpotId && (
                  <button
                    type="button"
                    onClick={() => void handleDeleteSpot(editingSpotId)}
                    className="rounded-lg border border-rose-500/50 bg-rose-500/15 px-3 py-2 text-rose-300 hover:bg-rose-500/25"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                )}
              </div>
            </form>

            <div className="mt-5 border-t border-slate-800 pt-3">
              <div className="mb-2 text-[10px] font-bold uppercase tracking-wider text-slate-400">
                All Anchors ({mapDetail.standing_spots.length})
              </div>
              <div className="space-y-1">
                {mapDetail.standing_spots.map((s) => (
                  <button
                    key={s.id}
                    onClick={() => selectSpotToEdit(s)}
                    className={`flex w-full items-center justify-between rounded-md border px-2.5 py-1.5 text-left text-[11px] ${
                      s.id === editingSpotId
                        ? "border-valoRed bg-valoRed/15 text-white"
                        : "border-slate-800 bg-slate-900/60 text-slate-300 hover:border-slate-600"
                    }`}
                  >
                    <span className="truncate font-medium">{s.label}</span>
                    <span className="ml-2 font-mono text-[9px] uppercase text-slate-400">
                      {s.zone} · {s.side.slice(0, 3)}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Tab 2: Ability Physics Profile Editor */}
      {tab === "physics" && (
        <div className="flex-1 overflow-y-auto p-6">
          <div className="mx-auto max-w-3xl rounded-2xl border border-slate-800 bg-panel p-6 shadow-xl">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
              <div>
                <h2 className="text-sm font-bold uppercase tracking-wider text-white">
                  Data-Driven Ability Physics Config
                </h2>
                <p className="mt-0.5 text-xs text-slate-400">
                  Changes take effect live on the Rust solver and flush the spatial trajectory cache.
                </p>
              </div>
              <select
                value={selectedAbilityId}
                onChange={(e) => {
                  const id = e.target.value;
                  setSelectedAbilityId(id);
                  const found = allAbilities.find((x) => x.ability.id === id)?.ability;
                  if (found) loadAbilityDraft(found);
                }}
                className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-semibold"
              >
                {allAbilities.map(({ agent, ability }) => (
                  <option key={ability.id} value={ability.id}>
                    {agent} — {ability.name} ({ability.calibration_status})
                  </option>
                ))}
              </select>
            </div>

            <form onSubmit={handleSaveAbility} className="mt-4 grid grid-cols-1 gap-4 text-xs sm:grid-cols-2">
              <div className="sm:col-span-2">
                <label className="text-[10px] uppercase text-slate-400">
                  Charge Speeds (comma-separated m/s)
                </label>
                <input
                  value={draftSpeeds}
                  onChange={(e) => setDraftSpeeds(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 font-mono"
                />
              </div>
              {[
                { label: "Gravity (m/s²)", val: draftGravity, set: setDraftGravity, step: "0.05" },
                { label: "Linear Air Drag (1/s)", val: draftDrag, set: setDraftDrag, step: "0.005" },
                { label: "Max Bounces (0-3)", val: draftMaxBounces, set: (v: number) => setDraftMaxBounces(Math.round(v)), step: "1" },
                { label: "Bounce Restitution (0-1)", val: draftRestitution, set: setDraftRestitution, step: "0.01" },
                { label: "Bounce Tangential Friction (0-1)", val: draftFriction, set: setDraftFriction, step: "0.01" },
                { label: "Floor Detonate Min Normal.y", val: draftFloorNy, set: setDraftFloorNy, step: "0.02" },
                { label: "Max Flight Time (s)", val: draftMaxTime, set: setDraftMaxTime, step: "0.05" },
                { label: "Jump-Throw Upward Boost (m/s)", val: draftJumpVz, set: setDraftJumpVz, step: "0.05" },
                { label: "Run-Throw Forward Boost (m/s)", val: draftRunVfwd, set: setDraftRunVfwd, step: "0.05" },
              ].map((f) => (
                <div key={f.label}>
                  <label className="text-[10px] uppercase text-slate-400">{f.label}</label>
                  <input
                    type="number"
                    step={f.step}
                    value={f.val}
                    onChange={(e) => f.set(parseFloat(e.target.value) || 0)}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 font-mono"
                  />
                </div>
              ))}
              <div>
                <label className="text-[10px] uppercase text-slate-400">Calibration Status</label>
                <select
                  value={draftStatus}
                  onChange={(e) => setDraftStatus(e.target.value as CalibrationStatus)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2"
                >
                  <option value="estimated">Estimated</option>
                  <option value="calibrated">Calibrated</option>
                </select>
              </div>
              <div>
                <label className="text-[10px] uppercase text-slate-400">Patch Version</label>
                <input
                  value={draftPatch}
                  onChange={(e) => setDraftPatch(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 font-mono"
                />
              </div>
              <div className="sm:col-span-2">
                <button
                  type="submit"
                  className="flex items-center gap-2 rounded-lg bg-valoRed px-5 py-2.5 text-xs font-bold uppercase tracking-wider text-white hover:bg-rose-500"
                >
                  <Save className="h-4 w-4" />
                  Save Physics Profile
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Tab 3: Calibration Lab */}
      {tab === "calibration" && mapDetail && (
        <div className="flex-1 overflow-y-auto p-6">
          <div className="mx-auto grid max-w-5xl grid-cols-1 gap-6 lg:grid-cols-2">
            {/* Record real in-game sample */}
            <form
              onSubmit={handleAddSample}
              className="space-y-3 rounded-2xl border border-slate-800 bg-panel p-5 text-xs shadow-xl"
            >
              <h2 className="text-sm font-bold uppercase tracking-wider text-white">
                Record In-Game Test Throw
              </h2>
              <p className="text-slate-400">
                Throw an ability from a known spot in a Valorant custom match, record its aim
                angle and observed landing spot, then run the Rust optimizer to minimize RMSE.
              </p>

              <div>
                <label className="text-[10px] uppercase text-slate-400">Ability</label>
                <select
                  value={selectedAbilityId}
                  onChange={async (e) => {
                    const id = e.target.value;
                    setSelectedAbilityId(id);
                    setFitResult(null);
                    setSamples(await solverApi.adminListSamples(token, id));
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2"
                >
                  {allAbilities.map(({ agent, ability }) => (
                    <option key={ability.id} value={ability.id}>
                      {agent} — {ability.name}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="text-[10px] uppercase text-slate-400">Standing Spot</label>
                <select
                  value={calSpotId}
                  onChange={(e) => setCalSpotId(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2"
                >
                  {mapDetail.standing_spots.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.zone} — {s.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-3 gap-2 font-mono">
                <div>
                  <label className="text-[10px] text-slate-400">Charge</label>
                  <input
                    type="number"
                    min={0}
                    max={3}
                    value={calCharge}
                    onChange={(e) => setCalCharge(parseInt(e.target.value, 10) || 0)}
                    className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5"
                  />
                </div>
                <div>
                  <label className="text-[10px] text-slate-400">Bounces</label>
                  <input
                    type="number"
                    min={0}
                    max={2}
                    value={calBounces}
                    onChange={(e) => setCalBounces(parseInt(e.target.value, 10) || 0)}
                    className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5"
                  />
                </div>
                <div>
                  <label className="text-[10px] text-slate-400">Throw</label>
                  <select
                    value={calThrowType}
                    onChange={(e) => setCalThrowType(e.target.value as ThrowType)}
                    className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5"
                  >
                    <option value="standing">Standing</option>
                    <option value="crouch">Crouch</option>
                    <option value="jump">Jump</option>
                    <option value="run">Run</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 font-mono">
                <div>
                  <label className="text-[10px] text-slate-400">Yaw (°)</label>
                  <input
                    type="number"
                    step="0.05"
                    value={calYaw}
                    onChange={(e) => setCalYaw(parseFloat(e.target.value) || 0)}
                    className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5"
                  />
                </div>
                <div>
                  <label className="text-[10px] text-slate-400">Pitch (°)</label>
                  <input
                    type="number"
                    step="0.05"
                    value={calPitch}
                    onChange={(e) => setCalPitch(parseFloat(e.target.value) || 0)}
                    className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5"
                  />
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2 font-mono">
                {(["Land X", "Land Y", "Land Z"] as const).map((lbl, i) => (
                  <div key={lbl}>
                    <label className="text-[10px] text-slate-400">{lbl}</label>
                    <input
                      type="number"
                      step="0.05"
                      value={calLand[i]}
                      onChange={(e) => {
                        const nxt: Vec3 = [...calLand] as Vec3;
                        nxt[i] = parseFloat(e.target.value) || 0;
                        setCalLand(nxt);
                      }}
                      className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1.5"
                    />
                  </div>
                ))}
              </div>

              <input
                value={calNotes}
                onChange={(e) => setCalNotes(e.target.value)}
                placeholder="Optional landmark note..."
                className="w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5"
              />

              <button
                type="submit"
                className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-slate-800 px-4 py-2 font-bold uppercase tracking-wider text-white ring-1 ring-slate-600 hover:bg-slate-700"
              >
                <Plus className="h-3.5 w-3.5" />
                Add Calibration Sample
              </button>
            </form>

            {/* Recorded samples + Rust Auto-Fitter */}
            <div className="space-y-4 rounded-2xl border border-slate-800 bg-panel p-5 text-xs shadow-xl">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold uppercase tracking-wider text-white">
                  Samples ({samples.length}) &amp; Auto-Fit
                </h2>
                <div className="flex gap-2">
                  <button
                    disabled={samples.length === 0}
                    onClick={() => void handleRunFit(false)}
                    className="rounded-lg border border-sky-400/50 bg-sky-500/15 px-3 py-1.5 font-bold text-sky-200 disabled:opacity-40"
                  >
                    Preview Fit
                  </button>
                  <button
                    disabled={samples.length === 0}
                    onClick={() => void handleRunFit(true)}
                    className="rounded-lg bg-valoRed px-3 py-1.5 font-bold text-white disabled:opacity-40"
                  >
                    Fit &amp; Apply
                  </button>
                </div>
              </div>

              {fitResult && (
                <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 font-mono text-[11px]">
                  <div className="font-bold text-emerald-300">
                    RMSE: {fitResult.rmse_before_m.toFixed(3)} m →{" "}
                    {fitResult.rmse_after_m.toFixed(3)} m ({fitResult.applied ? "APPLIED" : "PREVIEW"})
                  </div>
                  <div className="mt-1 text-slate-300">
                    speed_scale={fitResult.speed_scale.toFixed(4)} · gravity=
                    {fitResult.fitted_config.gravity.toFixed(3)} · drag=
                    {fitResult.fitted_config.linear_drag.toFixed(4)}
                  </div>
                  <div className="mt-0.5 text-slate-400">
                    speeds=[{fitResult.fitted_config.charge_speeds.join(", ")}]
                  </div>
                </div>
              )}

              <div className="max-h-80 space-y-1.5 overflow-y-auto">
                {samples.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-slate-700 p-6 text-center text-slate-400">
                    No samples recorded for this ability yet. Add 3–6 varied-pitch throws for the
                    tightest gravity &amp; velocity fit.
                  </div>
                ) : (
                  samples.map((s) => (
                    <div
                      key={s.id}
                      className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-900/70 px-3 py-2 font-mono text-[10px]"
                    >
                      <div>
                        <div className="font-bold text-slate-200">
                          {s.standing_spot_id} · C{s.charge_level} · {s.bounces}B · {s.throw_type}
                        </div>
                        <div className="text-slate-400">
                          aim=({s.yaw_deg.toFixed(2)}°, {s.pitch_deg.toFixed(2)}°) → land=(
                          {s.actual_landing[0].toFixed(2)}, {s.actual_landing[1].toFixed(2)},{" "}
                          {s.actual_landing[2].toFixed(2)})
                        </div>
                      </div>
                      <button
                        onClick={async () => {
                          await solverApi.adminDeleteSample(token, s.id);
                          setSamples(await solverApi.adminListSamples(token, selectedAbilityId));
                        }}
                        className="rounded p-1 text-slate-400 hover:bg-rose-500/20 hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
