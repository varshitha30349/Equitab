/** Thin typed fetch client. No fabricated fallbacks: a failed request throws
 *  and the caller renders an error state. */
import type {
  Conflict,
  DiagnoseRequest,
  DiagnosisSummary,
  EquityEvaluationDetail,
  EquityRequest,
  InductionRequest,
  InstanceImportResponse,
  JobAccepted,
  RepairGenerationSummary,
  RepairRequest,
  RunProgress,
  ScheduleResponse,
  SyntheticInstanceRequest,
  DashboardMetrics,
  EquityEvaluation,
  HealthStatus,
  InstanceDetail,
  InstanceSummary,
  InstanceVariant,
  Page,
  ReadinessStatus,
  RepairCandidate,
  SolverRun,
  IncidenceRecord,
  ExperimentConfigFile,
  ExperimentCreateRequest,
  ExperimentDetail,
  ExperimentProgress,
  ExperimentResults,
  ExperimentSummary,
} from "@/types/api";

const BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
      ...init,
    });
  } catch (cause) {
    throw new ApiError(
      "Could not reach the EQUITAB API. Check that the backend is running.",
      0,
      "network_error",
    );
  }

  if (!res.ok) {
    let message = `Request failed with status ${res.status}`;
    let code: string | undefined;
    try {
      const body = await res.json();
      message = body?.error?.message ?? body?.detail ?? message;
      code = body?.error?.code;
    } catch {
      /* response had no JSON body */
    }
    throw new ApiError(message, res.status, code);
  }

  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  health: () => request<HealthStatus>("/health"),
  ready: () => request<ReadinessStatus>("/ready"),

  listInstances: (limit = 25, offset = 0) =>
    request<Page<InstanceSummary>>(`/instances?limit=${limit}&offset=${offset}`),
  getInstance: (id: string) => request<InstanceDetail>(`/instances/${id}`),
  listVariants: (id: string) => request<InstanceVariant[]>(`/instances/${id}/variants`),

  listRuns: (variantId?: string, limit = 25) =>
    request<SolverRun[]>(
      `/runs?limit=${limit}${variantId ? `&variant_id=${variantId}` : ""}`,
    ),
  getRun: (id: string) => request<SolverRun>(`/runs/${id}`),

  listConflicts: (runId: string) => request<Conflict[]>(`/diagnosis/${runId}/conflicts`),
  listRepairs: (runId: string) => request<RepairCandidate[]>(`/repairs/${runId}`),
  listEquity: (repairId: string) => request<EquityEvaluation[]>(`/equity/${repairId}`),

  dashboard: (instanceId?: string) =>
    request<DashboardMetrics>(
      `/dashboard${instanceId ? `?instance_id=${instanceId}` : ""}`,
    ),

  /* ---------------- phase 2: pipeline ---------------- */

  createSynthetic: (body: SyntheticInstanceRequest) =>
    request<InstanceImportResponse>("/instances/synthetic", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  uploadInstance: async (file: File, name?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (name) form.append("name", name);
    const res = await fetch(`${BASE}/instances`, { method: "POST", body: form });
    if (!res.ok) {
      let message = `Upload failed with status ${res.status}`;
      try {
        message = (await res.json())?.detail ?? message;
      } catch {
        /* no JSON body */
      }
      throw new ApiError(message, res.status, "upload_rejected");
    }
    return (await res.json()) as InstanceImportResponse;
  },

  solveInstance: (id: string, timeLimit = 60, workers = 2) =>
    request<JobAccepted>(`/instances/${id}/solve`, {
      method: "POST",
      body: JSON.stringify({ time_limit_seconds: timeLimit, workers }),
    }),

  induce: (id: string, body: InductionRequest) =>
    request<JobAccepted>(`/instances/${id}/induce`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  diagnose: (id: string, body: DiagnoseRequest) =>
    request<JobAccepted>(`/instances/${id}/diagnose`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  repair: (id: string, body: RepairRequest) =>
    request<JobAccepted>(`/instances/${id}/repair`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  runProgress: (runId: string) => request<RunProgress>(`/runs/${runId}/progress`),
  runSchedule: (runId: string) => request<ScheduleResponse>(`/runs/${runId}/schedule`),

  diagnosisSummary: (runId: string) =>
    request<DiagnosisSummary>(`/diagnosis/${runId}`),

  repairSummary: (runId: string) =>
    request<RepairGenerationSummary>(`/repairs/run/${runId}`),

  instanceRepairs: (instanceId: string) =>
    request<RepairCandidate[]>(`/instances/${instanceId}/repairs`),

  incidence: (repairId: string) =>
    request<IncidenceRecord[]>(`/repairs/${repairId}/incidence`),

  equity: (repairId: string) =>
    request<EquityEvaluationDetail[]>(`/repairs/${repairId}/equity`),

  evaluateEquity: (repairId: string, body: EquityRequest) =>
    request<JobAccepted>(`/repairs/${repairId}/equity`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  /* --- experiments ------------------------------------------------- */

  experimentConfigs: () =>
    request<ExperimentConfigFile[]>("/experiment-configs"),

  experiments: (limit = 50) =>
    request<ExperimentSummary[]>(`/experiments?limit=${limit}`),

  experiment: (id: string) => request<ExperimentDetail>(`/experiments/${id}`),

  createExperiment: (body: ExperimentCreateRequest) =>
    request<ExperimentDetail>("/experiments", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  runExperiment: (id: string) =>
    request<ExperimentProgress>(`/experiments/${id}/run`, { method: "POST" }),

  experimentProgress: (id: string) =>
    request<ExperimentProgress>(`/experiments/${id}/progress`),

  experimentResults: (id: string) =>
    request<ExperimentResults>(`/experiments/${id}/results`),
};
