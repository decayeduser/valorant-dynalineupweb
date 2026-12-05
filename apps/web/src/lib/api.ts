import type {
  Ability,
  AgentWithAbilities,
  CalibrationFitRequest,
  CalibrationFitResult,
  CalibrationSample,
  CreateCalibrationSampleRequest,
  CreateSavedLineupRequest,
  MapDetail,
  MapReloadResponse,
  MapSummary,
  SavedLineup,
  SimulateRequest,
  SimulateResponse,
  SolveSpotRequest,
  SolveSpotResponse,
  SolveTargetRequest,
  SolveTargetResponse,
  StandingSpot,
  UpdateAbilityConfigRequest,
  UpsertStandingSpotRequest,
} from "@dvalolineup/api-types";

export const SOLVER_BASE_URL = (
  process.env.NEXT_PUBLIC_SOLVER_URL || "http://localhost:8080"
).replace(/\/$/, "");

export const BASE_PATH = (process.env.NEXT_PUBLIC_BASE_PATH || "").replace(/\/$/, "");

export function publicAssetUrl(relPath: string): string {
  const clean = relPath.startsWith("/") ? relPath : `/${relPath}`;
  return `${BASE_PATH}${clean}`;
}

export function resolveAssetUrl(pathOrUrl: string): string {
  if (pathOrUrl.startsWith("http://") || pathOrUrl.startsWith("https://")) {
    return pathOrUrl;
  }
  if (pathOrUrl.startsWith("/assets/")) {
    return `${SOLVER_BASE_URL}${pathOrUrl}`;
  }
  return publicAssetUrl(pathOrUrl);
}

export class SolverApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function requestJson<T>(
  path: string,
  init?: RequestInit & { adminToken?: string }
): Promise<T> {
  const headers: Record<string, string> = {
    "content-type": "application/json",
    ...(init?.headers as Record<string, string> | undefined),
  };
  if (init?.adminToken) {
    headers.authorization = `Bearer ${init.adminToken}`;
  }
  const resp = await fetch(`${SOLVER_BASE_URL}${path}`, {
    ...init,
    headers,
    cache: "no-store",
  });
  if (!resp.ok) {
    let code = "http_error";
    let message = `Request failed (${resp.status})`;
    try {
      const errBody = (await resp.json()) as { error?: string; message?: string };
      if (errBody.error) code = errBody.error;
      if (errBody.message) message = errBody.message;
    } catch {
      // keep default message
    }
    throw new SolverApiError(resp.status, code, message);
  }
  return (await resp.json()) as T;
}

export const solverApi = {
  listMaps: () => requestJson<MapSummary[]>("/api/v1/maps"),

  getMapDetail: (slug: string) => requestJson<MapDetail>(`/api/v1/maps/${encodeURIComponent(slug)}`),

  listAgents: () => requestJson<AgentWithAbilities[]>("/api/v1/agents"),

  solveTarget: (body: SolveTargetRequest, signal?: AbortSignal) =>
    requestJson<SolveTargetResponse>("/api/v1/solve/target", {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    }),

  solveSpot: (body: SolveSpotRequest, signal?: AbortSignal) =>
    requestJson<SolveSpotResponse>("/api/v1/solve/spot", {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    }),

  simulate: (body: SimulateRequest, signal?: AbortSignal) =>
    requestJson<SimulateResponse>("/api/v1/simulate", {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    }),

  createSavedLineup: (body: CreateSavedLineupRequest) =>
    requestJson<SavedLineup>("/api/v1/lineups", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  getSavedLineup: (code: string) =>
    requestJson<SavedLineup>(`/api/v1/lineups/${encodeURIComponent(code)}`),

  // Admin endpoints
  adminVerify: (adminToken: string) =>
    requestJson<{ ok: boolean; store: string }>("/api/v1/admin/verify", { adminToken }),

  adminUpsertSpot: (adminToken: string, body: UpsertStandingSpotRequest) =>
    requestJson<StandingSpot>("/api/v1/admin/spots", {
      method: "POST",
      body: JSON.stringify(body),
      adminToken,
    }),

  adminDeleteSpot: (adminToken: string, id: string) =>
    requestJson<{ deleted: boolean; id: string }>(
      `/api/v1/admin/spots/${encodeURIComponent(id)}`,
      { method: "DELETE", adminToken }
    ),

  adminUpdateAbility: (adminToken: string, id: string, body: UpdateAbilityConfigRequest) =>
    requestJson<Ability>(`/api/v1/admin/abilities/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(body),
      adminToken,
    }),

  adminListSamples: (adminToken: string, abilityId?: string) => {
    const q = abilityId ? `?ability_id=${encodeURIComponent(abilityId)}` : "";
    return requestJson<CalibrationSample[]>(`/api/v1/admin/calibration/samples${q}`, {
      adminToken,
    });
  },

  adminCreateSample: (adminToken: string, body: CreateCalibrationSampleRequest) =>
    requestJson<CalibrationSample>("/api/v1/admin/calibration/samples", {
      method: "POST",
      body: JSON.stringify(body),
      adminToken,
    }),

  adminDeleteSample: (adminToken: string, id: string) =>
    requestJson<{ deleted: boolean; id: string }>(
      `/api/v1/admin/calibration/samples/${encodeURIComponent(id)}`,
      { method: "DELETE", adminToken }
    ),

  adminFitCalibration: (adminToken: string, body: CalibrationFitRequest) =>
    requestJson<CalibrationFitResult>("/api/v1/admin/calibration/fit", {
      method: "POST",
      body: JSON.stringify(body),
      adminToken,
    }),

  adminReloadMaps: (adminToken: string) =>
    requestJson<MapReloadResponse>("/api/v1/admin/maps/reload", {
      method: "POST",
      adminToken,
    }),
};
