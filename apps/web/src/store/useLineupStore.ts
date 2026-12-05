import { create } from "zustand";
import type {
  Ability,
  AgentWithAbilities,
  BlockReason,
  LineupSolution,
  MapDetail,
  MapSummary,
  Side,
  SimulateResponse,
  SolveFilters,
  SpotSolveSummary,
  Vec3,
} from "@dvalolineup/api-types";
import { solverApi } from "@/lib/api";
import { MAP_CAMERA_BOOKMARKS } from "@/lib/presets";

export type InteractionMode = "target-first" | "stand-first";
export type CameraMode = "orbit" | "top-down" | "aim";

export interface CameraFocusTarget {
  pos: Vec3;
  target: Vec3;
  nonce: number;
}

interface LineupState {
  // Catalog
  maps: MapSummary[];
  activeMapDetail: MapDetail | null;
  agents: AgentWithAbilities[];
  activeAgentSlug: string;
  activeAbilityId: string;
  loadingCatalog: boolean;
  catalogError: string | null;

  // Interaction & UI state
  mode: InteractionMode;
  cameraMode: CameraMode;
  cameraFocus: CameraFocusTarget | null;
  showEdges: boolean;
  showSkybox: boolean;
  showCallouts: boolean;
  showMinimap: boolean;
  showAllArcs: boolean;

  // Active selections
  selectedTarget: Vec3 | null;
  selectedTargetNormal: Vec3 | null;
  selectedSpotId: string | null;
  hoveredSpotId: string | null;
  selectedSolutionId: string | null;

  // Filters
  filters: SolveFilters;

  // Solver results
  solving: boolean;
  solveError: string | null;
  lastSolveMs: number | null;
  lastSolveCached: boolean;
  targetSummaries: SpotSolveSummary[];
  spotSolutions: LineupSolution[];
  blockReason: BlockReason | null;
  blockDetail: string | null;

  // First-person aim micro-adjust simulation
  yawDeltaDeg: number;
  pitchDeltaDeg: number;
  simPreview: SimulateResponse | null;
  simulating: boolean;

  // Actions
  initCatalog: (initialParams?: {
    map?: string | null;
    ability?: string | null;
    spot?: string | null;
    mode?: InteractionMode | null;
    target?: Vec3 | null;
    camera?: CameraMode | null;
  }) => Promise<void>;
  selectMap: (slug: string) => Promise<void>;
  selectAgent: (slug: string) => void;
  selectAbility: (id: string) => void;
  setMode: (mode: InteractionMode) => void;
  setCameraMode: (cameraMode: CameraMode) => void;
  focusZone: (zoneId: "full" | "a" | "mid" | "b") => void;
  toggleEdges: () => void;
  toggleSkybox: () => void;
  toggleCallouts: () => void;
  toggleMinimap: () => void;
  toggleShowAllArcs: () => void;
  setHoveredSpotId: (id: string | null) => void;
  updateFilters: (patch: Partial<SolveFilters>) => void;
  setTarget: (pos: Vec3, normal?: Vec3) => Promise<void>;
  selectSpot: (spotId: string | null) => Promise<void>;
  selectSolution: (solutionId: string) => void;
  clearSelection: () => void;
  setAimMicroAdjust: (yawDelta: number, pitchDelta: number) => Promise<void>;
  resetAimMicroAdjust: () => void;
  reSolve: () => Promise<void>;
  getActiveAgent: () => AgentWithAbilities | null;
  getActiveAbility: () => Ability | null;
  getActiveSolution: () => LineupSolution | null;
}

let activeSolveController: AbortController | null = null;
let activeSimController: AbortController | null = null;
let focusNonce = 1;

function cancelSolve() {
  if (activeSolveController) {
    activeSolveController.abort();
    activeSolveController = null;
  }
}

export const useLineupStore = create<LineupState>((set, get) => ({
  maps: [],
  activeMapDetail: null,
  agents: [],
  activeAgentSlug: "sova",
  activeAbilityId: "sova-recon-bolt",
  loadingCatalog: false,
  catalogError: null,

  mode: "target-first",
  cameraMode: "orbit",
  cameraFocus: null,
  showEdges: true,
  showSkybox: false,
  showCallouts: true,
  showMinimap: true,
  showAllArcs: false,

  selectedTarget: null,
  selectedTargetNormal: null,
  selectedSpotId: null,
  hoveredSpotId: null,
  selectedSolutionId: null,

  filters: {
    side: "both" as Side,
    max_bounces: 1,
    allow_jump: true,
    allow_crouch: false,
    allow_run: false,
    include_two_bounce: false,
    charge_levels: null,
  },

  solving: false,
  solveError: null,
  lastSolveMs: null,
  lastSolveCached: false,
  targetSummaries: [],
  spotSolutions: [],
  blockReason: null,
  blockDetail: null,

  yawDeltaDeg: 0,
  pitchDeltaDeg: 0,
  simPreview: null,
  simulating: false,

  initCatalog: async (initialParams) => {
    set({ loadingCatalog: true, catalogError: null });
    try {
      const [maps, agents] = await Promise.all([
        solverApi.listMaps(),
        solverApi.listAgents(),
      ]);

      const chosenMapSlug =
        (initialParams?.map && maps.some((m) => m.slug === initialParams.map)
          ? initialParams.map
          : maps[0]?.slug) || "ascent";

      const detail = await solverApi.getMapDetail(chosenMapSlug);

      let chosenAbilityId = initialParams?.ability || "sova-recon-bolt";
      let chosenAgentSlug = "sova";
      const foundAgent = agents.find((a) =>
        a.abilities.some((ab) => ab.id === chosenAbilityId)
      );
      if (foundAgent) {
        chosenAgentSlug = foundAgent.slug;
      } else if (agents[0]?.abilities[0]) {
        chosenAgentSlug = agents[0].slug;
        chosenAbilityId = agents[0].abilities[0].id;
      }

      set({
        maps,
        activeMapDetail: detail,
        agents,
        activeAgentSlug: chosenAgentSlug,
        activeAbilityId: chosenAbilityId,
        mode: initialParams?.mode || "target-first",
        selectedSpotId: initialParams?.spot || null,
        selectedTarget: initialParams?.target || null,
        cameraMode: initialParams?.camera || "orbit",
        loadingCatalog: false,
      });

      if (initialParams?.target) {
        await get().reSolve();
        if (initialParams.camera === "aim" && !get().getActiveSolution()) {
          set({ cameraMode: "orbit" });
        }
      }
    } catch (err) {
      set({
        loadingCatalog: false,
        catalogError:
          err instanceof Error
            ? err.message
            : "Could not connect to the Rust physics solver server.",
      });
    }
  },

  selectMap: async (slug) => {
    cancelSolve();
    set({ loadingCatalog: true, catalogError: null });
    try {
      const detail = await solverApi.getMapDetail(slug);
      set({
        activeMapDetail: detail,
        selectedTarget: null,
        selectedTargetNormal: null,
        selectedSpotId: null,
        selectedSolutionId: null,
        targetSummaries: [],
        spotSolutions: [],
        blockReason: null,
        blockDetail: null,
        cameraMode: "orbit",
        cameraFocus: null,
        yawDeltaDeg: 0,
        pitchDeltaDeg: 0,
        simPreview: null,
        loadingCatalog: false,
      });
    } catch (err) {
      set({
        loadingCatalog: false,
        catalogError: err instanceof Error ? err.message : "Failed to load map.",
      });
    }
  },

  selectAgent: (slug) => {
    const agent = get().agents.find((a) => a.slug === slug);
    if (!agent || agent.abilities.length === 0) return;
    set({
      activeAgentSlug: slug,
      activeAbilityId: agent.abilities[0].id,
      yawDeltaDeg: 0,
      pitchDeltaDeg: 0,
      simPreview: null,
    });
    if (get().selectedTarget) {
      void get().reSolve();
    }
  },

  selectAbility: (id) => {
    const agent = get().agents.find((a) => a.abilities.some((ab) => ab.id === id));
    set({
      activeAbilityId: id,
      activeAgentSlug: agent ? agent.slug : get().activeAgentSlug,
      yawDeltaDeg: 0,
      pitchDeltaDeg: 0,
      simPreview: null,
    });
    if (get().selectedTarget) {
      void get().reSolve();
    }
  },

  setMode: (mode) => {
    set({ mode, solveError: null, yawDeltaDeg: 0, pitchDeltaDeg: 0, simPreview: null });
    if (mode === "stand-first" && !get().selectedSpotId) {
      const firstSpot = get().activeMapDetail?.standing_spots[0]?.id || null;
      if (firstSpot) set({ selectedSpotId: firstSpot });
    }
    if (get().selectedTarget) {
      void get().reSolve();
    }
  },

  setCameraMode: (cameraMode) => {
    if (cameraMode === "aim" && !get().getActiveSolution()) {
      return;
    }
    set({ cameraMode });
  },

  focusZone: (zoneId) => {
    const slug = get().activeMapDetail?.map.slug || "ascent";
    const list = MAP_CAMERA_BOOKMARKS[slug] || MAP_CAMERA_BOOKMARKS.ascent;
    const bm = list.find((b) => b.id === zoneId) || list[0];
    if (!bm) return;
    set({
      cameraMode: "orbit",
      cameraFocus: { pos: bm.pos, target: bm.target, nonce: ++focusNonce },
    });
  },

  toggleEdges: () => set((s) => ({ showEdges: !s.showEdges })),
  toggleSkybox: () => set((s) => ({ showSkybox: !s.showSkybox })),
  toggleCallouts: () => set((s) => ({ showCallouts: !s.showCallouts })),
  toggleMinimap: () => set((s) => ({ showMinimap: !s.showMinimap })),
  toggleShowAllArcs: () => set((s) => ({ showAllArcs: !s.showAllArcs })),
  setHoveredSpotId: (hoveredSpotId) => set({ hoveredSpotId }),

  updateFilters: (patch) => {
    set((s) => ({
      filters: { ...s.filters, ...patch },
      yawDeltaDeg: 0,
      pitchDeltaDeg: 0,
      simPreview: null,
    }));
    if (get().selectedTarget) {
      void get().reSolve();
    }
  },

  setTarget: async (pos, normal) => {
    set({
      selectedTarget: pos,
      selectedTargetNormal: normal || [0, 1, 0],
      yawDeltaDeg: 0,
      pitchDeltaDeg: 0,
      simPreview: null,
      solveError: null,
    });
    if (get().cameraMode === "aim") {
      set({ cameraMode: "orbit" });
    }
    await get().reSolve();
  },

  selectSpot: async (spotId) => {
    const state = get();
    set({
      selectedSpotId: spotId,
      selectedSolutionId: null,
      yawDeltaDeg: 0,
      pitchDeltaDeg: 0,
      simPreview: null,
      solveError: null,
    });

    if (!spotId) {
      set({ spotSolutions: [], blockReason: null, blockDetail: null, cameraMode: "orbit" });
      return;
    }

    if (!state.selectedTarget || !state.activeMapDetail) {
      return;
    }

    cancelSolve();
    const ctrl = new AbortController();
    activeSolveController = ctrl;
    set({ solving: true });
    try {
      const res = await solverApi.solveSpot(
        {
          map_slug: state.activeMapDetail.map.slug,
          ability_id: state.activeAbilityId,
          standing_spot_id: spotId,
          target: state.selectedTarget,
          filters: state.filters,
        },
        ctrl.signal
      );
      set({
        solving: false,
        lastSolveMs: res.solve_ms,
        lastSolveCached: res.cached,
        spotSolutions: res.solutions,
        selectedSolutionId: res.solutions[0]?.id || null,
        blockReason: res.block_reason,
        blockDetail: res.block_detail,
      });
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
      set({
        solving: false,
        solveError: err instanceof Error ? err.message : "Failed to solve spot trajectories.",
      });
    }
  },

  selectSolution: (solutionId) => {
    set({
      selectedSolutionId: solutionId,
      yawDeltaDeg: 0,
      pitchDeltaDeg: 0,
      simPreview: null,
    });
  },

  clearSelection: () => {
    cancelSolve();
    set({
      selectedTarget: null,
      selectedTargetNormal: null,
      selectedSpotId: null,
      selectedSolutionId: null,
      targetSummaries: [],
      spotSolutions: [],
      blockReason: null,
      blockDetail: null,
      solveError: null,
      cameraMode: "orbit",
      yawDeltaDeg: 0,
      pitchDeltaDeg: 0,
      simPreview: null,
    });
  },

  reSolve: async () => {
    const state = get();
    if (!state.activeMapDetail || !state.selectedTarget) return;
    cancelSolve();
    const ctrl = new AbortController();
    activeSolveController = ctrl;
    set({ solving: true, solveError: null });

    try {
      if (state.mode === "stand-first" && state.selectedSpotId) {
        const res = await solverApi.solveSpot(
          {
            map_slug: state.activeMapDetail.map.slug,
            ability_id: state.activeAbilityId,
            standing_spot_id: state.selectedSpotId,
            target: state.selectedTarget,
            filters: state.filters,
          },
          ctrl.signal
        );
        set({
          solving: false,
          lastSolveMs: res.solve_ms,
          lastSolveCached: res.cached,
          spotSolutions: res.solutions,
          selectedSolutionId: res.solutions[0]?.id || null,
          blockReason: res.block_reason,
          blockDetail: res.block_detail,
        });
      } else {
        const res = await solverApi.solveTarget(
          {
            map_slug: state.activeMapDetail.map.slug,
            ability_id: state.activeAbilityId,
            target: state.selectedTarget,
            filters: state.filters,
          },
          ctrl.signal
        );

        const keepCurrent =
          state.selectedSpotId &&
          res.spots.some((s) => s.standing_spot_id === state.selectedSpotId && s.valid);
        const bestSpot = res.spots.find((s) => s.valid);
        const chosenSpotId = keepCurrent
          ? state.selectedSpotId
          : bestSpot?.standing_spot_id || null;

        set({
          targetSummaries: res.spots,
          lastSolveMs: res.solve_ms,
          lastSolveCached: res.cached,
          selectedSpotId: chosenSpotId,
          blockReason: chosenSpotId ? null : res.spots[0]?.block_reason || null,
          blockDetail: chosenSpotId
            ? null
            : "No predefined standing spot found a clear trajectory for this target with current filters.",
        });

        if (chosenSpotId) {
          const spotRes = await solverApi.solveSpot(
            {
              map_slug: state.activeMapDetail.map.slug,
              ability_id: state.activeAbilityId,
              standing_spot_id: chosenSpotId,
              target: state.selectedTarget,
              filters: state.filters,
            },
            ctrl.signal
          );
          set({
            solving: false,
            spotSolutions: spotRes.solutions,
            selectedSolutionId: spotRes.solutions[0]?.id || null,
            blockReason: spotRes.block_reason,
            blockDetail: spotRes.block_detail,
          });
        } else {
          set({
            solving: false,
            spotSolutions: [],
            selectedSolutionId: null,
          });
        }
      }
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
      set({
        solving: false,
        solveError: err instanceof Error ? err.message : "Physics solver request failed.",
      });
    }
  },

  setAimMicroAdjust: async (yawDeltaDeg, pitchDeltaDeg) => {
    set({ yawDeltaDeg, pitchDeltaDeg });
    if (Math.abs(yawDeltaDeg) < 0.001 && Math.abs(pitchDeltaDeg) < 0.001) {
      set({ simPreview: null, simulating: false });
      return;
    }
    const state = get();
    const sol = state.getActiveSolution();
    if (!sol || !state.activeMapDetail) return;

    if (activeSimController) activeSimController.abort();
    const ctrl = new AbortController();
    activeSimController = ctrl;
    set({ simulating: true });

    try {
      const sim = await solverApi.simulate(
        {
          map_slug: state.activeMapDetail.map.slug,
          ability_id: state.activeAbilityId,
          standing_spot_id: sol.standing_spot_id,
          yaw_deg: sol.yaw_deg + yawDeltaDeg,
          pitch_deg: sol.pitch_deg + pitchDeltaDeg,
          charge_level: sol.charge_level,
          desired_bounces: sol.bounces,
          throw_type: sol.throw_type,
          reference_target: state.selectedTarget,
        },
        ctrl.signal
      );
      set({ simPreview: sim, simulating: false });
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
      set({ simulating: false });
    }
  },

  resetAimMicroAdjust: () => {
    if (activeSimController) activeSimController.abort();
    set({ yawDeltaDeg: 0, pitchDeltaDeg: 0, simPreview: null, simulating: false });
  },

  getActiveAgent: () => {
    const { agents, activeAgentSlug } = get();
    return agents.find((a) => a.slug === activeAgentSlug) || agents[0] || null;
  },

  getActiveAbility: () => {
    const { agents, activeAbilityId } = get();
    for (const a of agents) {
      const ab = a.abilities.find((x) => x.id === activeAbilityId);
      if (ab) return ab;
    }
    return null;
  },

  getActiveSolution: () => {
    const { spotSolutions, selectedSolutionId } = get();
    if (spotSolutions.length === 0) return null;
    return spotSolutions.find((s) => s.id === selectedSolutionId) || spotSolutions[0];
  },
}));
