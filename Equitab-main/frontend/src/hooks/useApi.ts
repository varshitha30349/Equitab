import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

/** Queries are conservative: no polling by default, and no retry storms when
 *  the backend is simply not running. */
const BASE = { retry: 1, staleTime: 15_000 } as const;

export function useHealth() {
  return useQuery({ queryKey: ["health"], queryFn: api.health, ...BASE });
}

export function useReadiness() {
  return useQuery({
    queryKey: ["ready"],
    queryFn: api.ready,
    refetchInterval: 30_000,
    ...BASE,
  });
}

export function useDashboard(instanceId?: string) {
  return useQuery({
    queryKey: ["dashboard", instanceId ?? null],
    queryFn: () => api.dashboard(instanceId),
    ...BASE,
  });
}

export function useInstances(limit = 25, offset = 0) {
  return useQuery({
    queryKey: ["instances", limit, offset],
    queryFn: () => api.listInstances(limit, offset),
    ...BASE,
  });
}

export function useInstance(id?: string) {
  return useQuery({
    queryKey: ["instance", id],
    queryFn: () => api.getInstance(id!),
    enabled: Boolean(id),
    ...BASE,
  });
}

export function useVariants(id?: string) {
  return useQuery({
    queryKey: ["variants", id],
    queryFn: () => api.listVariants(id!),
    enabled: Boolean(id),
    ...BASE,
  });
}

export function useRuns(variantId?: string, limit = 25) {
  return useQuery({
    queryKey: ["runs", variantId ?? null, limit],
    queryFn: () => api.listRuns(variantId, limit),
    ...BASE,
  });
}

export function useConflicts(runId?: string) {
  return useQuery({
    queryKey: ["conflicts", runId],
    queryFn: () => api.listConflicts(runId!),
    enabled: Boolean(runId),
    ...BASE,
  });
}

export function useRepairs(runId?: string) {
  return useQuery({
    queryKey: ["repairs", runId],
    queryFn: () => api.listRepairs(runId!),
    enabled: Boolean(runId),
    ...BASE,
  });
}

export function useEquity(repairId?: string) {
  return useQuery({
    queryKey: ["equity", repairId],
    queryFn: () => api.listEquity(repairId!),
    enabled: Boolean(repairId),
    ...BASE,
  });
}

/* ------------------------------------------------------------------ *
 * Phase 2: pipeline hooks
 * ------------------------------------------------------------------ */

export function useRunsByStage(stage: string, limit = 50) {
  return useQuery({
    queryKey: ["runs", "stage", stage, limit],
    queryFn: async () => {
      const runs = await api.listRuns(undefined, limit);
      return runs.filter((r) => r.stage === stage);
    },
    ...BASE,
  });
}

/** Polls while a run is still queued or running, then stops.
 *  Progress is persisted server-side, so polling is sufficient and no
 *  socket is held open. */
export function useRunProgress(runId?: string, active = true) {
  return useQuery({
    queryKey: ["run-progress", runId],
    queryFn: () => api.runProgress(runId!),
    enabled: Boolean(runId) && active,
    refetchInterval: (query) => {
      const s = query.state.data?.status;
      return s === "queued" || s === "running" ? 2000 : false;
    },
    retry: 1,
  });
}

export function useDiagnosisSummary(runId?: string) {
  return useQuery({
    queryKey: ["diagnosis-summary", runId],
    queryFn: () => api.diagnosisSummary(runId!),
    enabled: Boolean(runId),
    ...BASE,
  });
}

export function useRepairSummary(runId?: string) {
  return useQuery({
    queryKey: ["repair-summary", runId],
    queryFn: () => api.repairSummary(runId!),
    enabled: Boolean(runId),
    ...BASE,
  });
}

export function useInstanceRepairs(instanceId?: string) {
  return useQuery({
    queryKey: ["instance-repairs", instanceId],
    queryFn: () => api.instanceRepairs(instanceId!),
    enabled: Boolean(instanceId),
    ...BASE,
  });
}

export function useIncidence(repairId?: string) {
  return useQuery({
    queryKey: ["incidence", repairId],
    queryFn: () => api.incidence(repairId!),
    enabled: Boolean(repairId),
    ...BASE,
  });
}

export function useEquityDetail(repairId?: string) {
  return useQuery({
    queryKey: ["equity-detail", repairId],
    queryFn: () => api.equity(repairId!),
    enabled: Boolean(repairId),
    ...BASE,
  });
}

export function useRunSchedule(runId?: string) {
  return useQuery({
    queryKey: ["run-schedule", runId],
    queryFn: () => api.runSchedule(runId!),
    enabled: Boolean(runId),
    ...BASE,
  });
}

/* --- experiments ---------------------------------------------------- */

export function useExperimentConfigs() {
  return useQuery({
    queryKey: ["experiment-configs"],
    queryFn: () => api.experimentConfigs(),
    ...BASE,
  });
}

export function useExperiments(limit = 50) {
  return useQuery({
    queryKey: ["experiments", limit],
    queryFn: () => api.experiments(limit),
    ...BASE,
  });
}

/** Polls while the experiment is queued or running, then stops. */
export function useExperimentProgress(id?: string) {
  return useQuery({
    queryKey: ["experiment-progress", id],
    queryFn: () => api.experimentProgress(id!),
    enabled: Boolean(id),
    refetchInterval: (query) => {
      const s = query.state.data?.status;
      return s === "queued" || s === "running" ? 2000 : false;
    },
    ...BASE,
  });
}

export function useExperimentResults(id?: string) {
  return useQuery({
    queryKey: ["experiment-results", id],
    queryFn: () => api.experimentResults(id!),
    enabled: Boolean(id),
    ...BASE,
  });
}

export function useRunExperiment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.runExperiment(id),
    onSuccess: (_data, id) => {
      qc.invalidateQueries({ queryKey: ["experiments"] });
      qc.invalidateQueries({ queryKey: ["experiment-progress", id] });
    },
  });
}

export function useCreateExperiment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (configFile: string) =>
      api.createExperiment({ config_file: configFile }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["experiments"] }),
  });
}
