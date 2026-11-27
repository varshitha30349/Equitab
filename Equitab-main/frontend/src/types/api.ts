/**
 * Typed contracts mirroring backend/app/schemas/domain.py.
 * When one side changes, change both.
 *
 * Every measured field is nullable. `null` means the pipeline has not computed
 * that value yet — it is never a zero and must never be rendered as one.
 */

export type InstanceSource = "upload" | "synthetic" | "benchmark";
export type InductionMethod = "none" | "capacity_tighten" | "demand_broaden";
export type RunStage = "parse" | "solve" | "diagnose" | "repair" | "equity";
export type RunStatus =
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "timeout"
  | "cancelled";
export type FeasibilityStatus = "unknown" | "feasible" | "infeasible";
export type Granularity = "student" | "course" | "two_level";

/** The four relaxable constraint families. Physical-impossibility constraints
 *  (one room cannot host two classes at once) are never relaxable. */
export type ConstraintFamily =
  | "class_limit"
  | "room_capacity"
  | "availability"
  | "course_demand";

export interface HealthStatus {
  status: "ok" | "degraded" | "down";
  service: string;
  version: string;
  environment: string;
  timestamp: string;
}

export interface DependencyHealth {
  name: string;
  status: "ok" | "down" | "unknown";
  detail?: string | null;
  latency_ms?: number | null;
}

export interface ReadinessStatus {
  status: "ok" | "degraded" | "down";
  dependencies: DependencyHealth[];
  timestamp: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface InstanceSummary {
  id: string;
  name: string;
  source: InstanceSource;
  description?: string | null;
  n_students?: number | null;
  n_courses?: number | null;
  n_classes?: number | null;
  n_rooms?: number | null;
  n_conflict_pairs?: number | null;
  created_at: string;
}

export interface InstanceDetail extends InstanceSummary {
  n_distributions?: number | null;
  n_student_class_vars?: number | null;
  /** Output of validate_parse(). An empty array is the only evidence that the
   *  ITC-2019 schema assumptions actually held for this file. */
  parse_warnings?: string[] | null;
  generator_config?: Record<string, unknown> | null;
}

export interface InstanceVariant {
  id: string;
  instance_id: string;
  label: string;
  induction_method: InductionMethod;
  induction_parameter?: number | null;
  seed: number;
  feasibility: FeasibilityStatus;
  created_at: string;
}

export interface SolverRun {
  id: string;
  variant_id: string;
  stage: RunStage;
  status: RunStatus;
  granularity?: Granularity | null;
  method?: string | null;
  solver_name?: string | null;
  solver_version?: string | null;
  workers?: number | null;
  time_limit_seconds?: number | null;
  seed?: number | null;
  wall_seconds?: number | null;
  solver_calls?: number | null;
  objective_value?: number | null;
  optimality_gap?: number | null;
  model_variables?: number | null;
  model_constraints?: number | null;
  n_relaxables?: number | null;
  /** Two-level diagnosis is measured per stage, not only in total. */
  level_1_seconds?: number | null;
  level_2_seconds?: number | null;
  level_1_mus_size?: number | null;
  level_2_mus_size?: number | null;
  implicated_courses?: string[] | null;
  /** False means repair generation stopped on a budget, not on exhaustion. */
  exhaustive?: boolean | null;
  stop_reason?: string | null;
  progress_stage?: string | null;
  progress_percent?: number | null;
  error_message?: string | null;
  created_at: string;
}

export interface ConflictMember {
  relaxable_key: string;
  family: ConstraintFamily;
  /** Domain-level rendering, template-based and provenance-driven. */
  description: string;
  class_ref?: string | null;
  course_ref?: string | null;
  student_ref?: string | null;
  room_ref?: string | null;
}

/** A minimal unsatisfiable subset. Minimal with respect to set inclusion,
 *  not cardinality. */
export interface Conflict {
  id: string;
  run_id: string;
  ordinal: number;
  /** The raw solver core this was minimised from. Kept visible because the
   *  reduction CP-SAT achieves on its own has been measured as negligible. */
  core_size?: number | null;
  mus_size: number;
  minimised: boolean;
  /** 1 = coarse course-granularity pass, 2 = student-level refinement. */
  level?: number | null;
  granularity?: Granularity | null;
  members: ConflictMember[];
}

export interface RepairMember {
  relaxable_key: string;
  family: ConstraintFamily;
  description: string;
  magnitude?: number | null;
}

/** A minimal correction set — a minimal hitting set of the conflict family. */
export interface RepairCandidate {
  id: string;
  run_id: string;
  ordinal: number;
  cardinality: number;
  verified_feasible: boolean;
  verified_minimal: boolean;
  repair_cost?: number | null;
  total_incidence?: number | null;
  worst_incidence?: number | null;
  gini?: number | null;
  members: RepairMember[];
}

export interface IncidenceRecord {
  student_ref: string;
  burden: number;
  breakdown?: Record<string, number> | null;
}

export interface EquityEvaluation {
  id: string;
  repair_id: string;
  lambda_value: number;
  owa_weights_label: string;
  retained_levels?: number[] | null;
  owa_value: number;
  efficiency_value: number;
  combined_value: number;
  price_of_equitable_repair?: number | null;
  attribution_constants?: Record<string, number> | null;
}

export interface DashboardMetrics {
  instance?: InstanceSummary | null;
  variant?: InstanceVariant | null;
  feasibility: FeasibilityStatus;
  n_students?: number | null;
  n_courses?: number | null;
  n_classes?: number | null;
  n_conflict_pairs?: number | null;
  n_conflicts?: number | null;
  n_repair_candidates?: number | null;
  worst_incidence?: number | null;
  owa_value?: number | null;
  repair_cost?: number | null;
  solver_seconds?: number | null;
  conflict_family_distribution: Record<string, number>;
  recent_runs: SolverRun[];
}

export const CONSTRAINT_FAMILY_LABEL: Record<ConstraintFamily, string> = {
  class_limit: "Class limit",
  room_capacity: "Room capacity",
  availability: "Availability",
  course_demand: "Course demand",
};

/* ------------------------------------------------------------------ *
 * Phase 2: pipeline types. Mirrors backend/app/schemas/domain.py.
 * ------------------------------------------------------------------ */

export interface InstanceImportResponse {
  instance_id: string;
  name: string;
  source: InstanceSource;
  summary: Record<string, number>;
  parse_warnings: string[];
}

export interface JobAccepted {
  run_id: string;
  variant_id?: string | null;
  task_id?: string | null;
  stage: RunStage;
  status: RunStatus;
}

export interface RunProgress {
  run_id: string;
  stage: RunStage;
  status: RunStatus;
  progress_stage?: string | null;
  progress_percent?: number | null;
  progress_detail?: Record<string, unknown> | null;
  wall_seconds?: number | null;
  error_message?: string | null;
}

export interface DiagnosisSummary {
  run_id: string;
  status: RunStatus;
  granularity?: Granularity | null;
  method?: string | null;
  /** Measured separately so the two-level trade-off stays visible. */
  level_1_runtime?: number | null;
  level_2_runtime?: number | null;
  total_runtime?: number | null;
  level_1_mus_size?: number | null;
  level_2_mus_size?: number | null;
  implicated_courses?: string[] | null;
  solver_calls?: number | null;
  conflicts: Conflict[];
}

export interface RepairCandidateDetail extends RepairCandidate {
  /** Whether verification RAN — distinct from whether it concluded minimal. */
  minimality_checked: boolean;
  necessary_count?: number | null;
  redundant_count?: number | null;
  undetermined_count?: number | null;
  solver_seconds?: number | null;
  affected_students?: number | null;
  cost_components?: Record<string, number> | null;
  relaxation_magnitudes?: Record<string, number> | null;
}

export interface RepairGenerationSummary {
  run_id: string;
  status: RunStatus;
  /** False means the search stopped on a budget, not on exhaustion. */
  exhaustive?: boolean | null;
  stop_reason?: string | null;
  solver_calls?: number | null;
  wall_seconds?: number | null;
  candidates: RepairCandidateDetail[];
}

export type PoERStatus = "ok" | "undefined_zero_baseline" | "not_available";

export interface EquityEvaluationDetail extends EquityEvaluation {
  poer_status?: PoERStatus | null;
  worst_case_incidence?: number | null;
  total_incidence?: number | null;
  mean_incidence?: number | null;
  gini?: number | null;
  tail_levels?: Record<string, number> | null;
}

export interface ScheduleClassRow {
  class_ref: string;
  course_ref: string;
  days?: string | null;
  start?: number | null;
  length?: number | null;
  weeks?: string | null;
  room_ref?: string | null;
  enrolled: number;
  limit?: number | null;
  room_capacity?: number | null;
  over_limit: number;
  over_room_capacity: number;
  time_penalty: number;
  room_penalty: number;
}

export interface ScheduleResponse {
  status: string;
  objective_value?: number | null;
  optimality_gap?: number | null;
  efficiency?: Record<string, number>;
  relaxation?: Record<string, number>;
  n_classes?: number;
  classes?: ScheduleClassRow[];
  reason?: string;
}

export interface SyntheticInstanceRequest {
  name: string;
  n_courses: number;
  sections_per_course: number;
  n_students: number;
  courses_per_student: number;
  n_rooms: number;
  room_capacity: number;
  class_limit: number;
  n_periods: number;
  seed: number;
}

export interface InductionRequest {
  strategy: InductionMethod;
  beta?: number;
  extra_courses_per_student?: number;
  seed: number;
  time_limit_seconds?: number;
}

export interface DiagnoseRequest {
  variant_id?: string;
  diagnosis_granularity: Granularity;
  method: "deletion" | "quickxplain";
  call_time_limit_seconds?: number;
  budget_seconds?: number;
}

export interface RepairRequest {
  variant_id?: string;
  granularity: Granularity;
  max_candidates?: number;
  budget_seconds?: number;
  call_time_limit_seconds?: number;
}

export interface EquityRequest {
  lambdas: number[];
  scheme: "uniform" | "decreasing" | "worst_case" | "custom";
  custom_weights?: number[];
  attribution_constants?: {
    theta_limit: number;
    theta_room_capacity: number;
    theta_availability: number;
    theta_demand: number;
  };
  granularity?: Granularity;
}

/* ------------------------------------------------------------------ *
 * Phase 3: experiments. Mirrors backend/app/schemas/domain.py.
 *
 * Every measured field is nullable. `null` means NOT MEASURED and is
 * rendered as an explicit empty state — never as a zero.
 * ------------------------------------------------------------------ */

export type ExperimentStatus =
  | "draft"
  | "queued"
  | "running"
  | "succeeded"
  | "partial"
  | "failed"
  | "cancelled";

export type ExperimentMethod =
  | "b1_weighted_elastic"
  | "b2_solver_default"
  | "b3_min_cardinality_mcs"
  | "b4_two_stage"
  | "proposed_mcs_owa";

/** Each of these is a RESULT. A timeout says something about the method at
 *  that scale; an unrepaired instance says the correction-set search found
 *  nothing inside its budget. None is a missing value. */
export type ExperimentRecordStatus =
  | "completed"
  | "feasible_no_repair_needed"
  | "infeasible_unrepaired"
  | "timeout"
  | "error";

export const METHOD_LABEL: Record<ExperimentMethod, string> = {
  b1_weighted_elastic: "B1 weighted elastic",
  b2_solver_default: "B2 solver default",
  b3_min_cardinality_mcs: "B3 min-cardinality MCS",
  b4_two_stage: "B4 two-stage",
  proposed_mcs_owa: "EQUITAB MCS + OWA",
};

export const METHOD_SHORT: Record<ExperimentMethod, string> = {
  b1_weighted_elastic: "B1",
  b2_solver_default: "B2",
  b3_min_cardinality_mcs: "B3",
  b4_two_stage: "B4",
  proposed_mcs_owa: "EQUITAB",
};

export const RECORD_STATUS_LABEL: Record<ExperimentRecordStatus, string> = {
  completed: "Completed",
  feasible_no_repair_needed: "Feasible, no repair needed",
  infeasible_unrepaired: "Infeasible, unrepaired",
  timeout: "Timed out",
  error: "Error",
};

export interface ExperimentSummary {
  id: string;
  name: string;
  description?: string | null;
  status: ExperimentStatus;
  ablation?: string | null;
  n_cells_planned?: number | null;
  n_cells_done?: number | null;
  progress_stage?: string | null;
  progress_percent?: number | null;
  commit_hash?: string | null;
  /** True means the measurement cannot be reproduced from the commit alone. */
  working_tree_dirty?: boolean | null;
  wall_seconds?: number | null;
  created_at: string;
}

export interface ExperimentDetail extends ExperimentSummary {
  config: Record<string, unknown>;
  environment?: Record<string, unknown> | null;
  started_at?: string | null;
  finished_at?: string | null;
  raw_path?: string | null;
  log_path?: string | null;
  summary_json_path?: string | null;
  summary_csv_path?: string | null;
  error_message?: string | null;
}

export interface ExperimentProgress {
  experiment_id: string;
  status: ExperimentStatus;
  n_cells_planned?: number | null;
  n_cells_done?: number | null;
  progress_stage?: string | null;
  progress_percent?: number | null;
  error_message?: string | null;
}

export interface ExperimentRecord {
  id: string;
  record_id: string;
  method: ExperimentMethod;
  status: ExperimentRecordStatus;
  run_index: number;

  instance_name?: string | null;
  instance_source?: string | null;
  /** True ONLY when an actual ITC-2019 file was parsed and validated. */
  instance_is_benchmark: boolean;
  instance_fingerprint?: string | null;
  induction_method?: string | null;
  induction_parameter?: number | null;
  n_students?: number | null;
  n_courses?: number | null;
  n_classes?: number | null;
  n_conflict_pairs?: number | null;
  parse_warnings?: string[] | null;

  diagnosis_granularity?: Granularity | null;
  diagnosis_method?: string | null;
  /** Null for a method with no lambda in its objective. Not zero. */
  lambda_value?: number | null;
  owa_scheme?: string | null;
  budget_seconds?: number | null;
  max_candidates?: number | null;

  feasibility_status?: string | null;
  /** A budget was hit. Cardinalities are observed minima, not minima. */
  truncated: boolean;
  notes?: string[] | null;
  error_message?: string | null;

  model_variables?: number | null;
  model_constraints?: number | null;
  n_relaxables?: number | null;

  diagnosis_status?: string | null;
  level_1_mus_size?: number | null;
  level_2_mus_size?: number | null;
  level_1_seconds?: number | null;
  level_2_seconds?: number | null;
  diagnosis_seconds?: number | null;
  diagnosis_solver_calls?: number | null;
  implicated_courses?: string[] | null;

  n_candidates?: number | null;
  selected_cardinality?: number | null;
  selected_keys?: string[] | null;
  selected_families?: Record<string, number> | null;
  repair_verified_feasible?: boolean | null;
  /** Null means minimality was never checked: unknown, not false. */
  repair_verified_minimal?: boolean | null;
  repair_exhaustive?: boolean | null;
  repair_stop_reason?: string | null;
  repair_solver_calls?: number | null;
  repair_seconds?: number | null;

  solution_status?: string | null;
  efficiency_value?: number | null;
  objective_value?: number | null;
  optimality_gap?: number | null;
  relaxation_magnitudes?: Record<string, number> | null;

  total_incidence?: number | null;
  worst_incidence?: number | null;
  mean_incidence?: number | null;
  affected_students?: number | null;
  gini?: number | null;
  owa_value?: number | null;
  combined_value?: number | null;
  tail_levels?: Record<string, number> | null;
  poer_value?: number | null;
  poer_status?: PoERStatus | string | null;

  wall_seconds?: number | null;
}

/** One aggregate cell. `n_measured` says how many records it came from, so an
 *  average over three of five runs reads as an average over three. */
export interface AggregateStat {
  mean?: number | null;
  median?: number | null;
  min?: number | null;
  max?: number | null;
  n_measured: number;
}

export interface AggregateRow {
  label: string;
  method?: ExperimentMethod;
  lambda_value?: number;
  n_students?: number | null;
  diagnosis_granularity?: string;
  n_records: number;
  n_timeouts?: number;
  statuses: Partial<Record<ExperimentRecordStatus, number>>;
  any_truncated: boolean;
  any_non_exhaustive: boolean;
  /** False unless every contributing record came from a real ITC-2019 file. */
  benchmark: boolean;
  minimality: {
    verified_minimal: number;
    verified_not_minimal: number;
    unknown: number;
  };
  [metric: string]: unknown;
}

export interface PoERRow {
  method: ExperimentMethod;
  instance_fingerprint?: string | null;
  diagnosis_granularity?: string | null;
  run_index: number;
  lambda_value: number;
  efficiency_value?: number | null;
  poer_value?: number | null;
  poer_status?: string | null;
  selected_cardinality?: number | null;
  owa_value?: number | null;
  worst_incidence?: number | null;
  total_incidence?: number | null;
  truncated: boolean;
}

export interface ExperimentInstanceRow {
  fingerprint: string;
  instance_name?: string | null;
  source?: string | null;
  is_benchmark: boolean;
  n_students?: number | null;
  n_courses?: number | null;
  n_classes?: number | null;
  n_rooms?: number | null;
  n_conflict_pairs?: number | null;
  induction_method?: string | null;
  induction_parameter?: number | null;
  induction_seed?: number | null;
  parse_warnings?: string[] | null;
  generator_config?: Record<string, unknown> | null;
}

export interface ExperimentResults {
  experiment_id: string;
  status: ExperimentStatus;
  commit_hash?: string | null;
  working_tree_dirty?: boolean | null;
  n_records: number;
  /** Must be shown wherever these numbers are shown. */
  caveats: string[];
  instances: ExperimentInstanceRow[];
  comparison: AggregateRow[];
  lambda_sweep: AggregateRow[];
  scale: AggregateRow[];
  price_of_equitable_repair: PoERRow[];
  records: ExperimentRecord[];
}

export interface ExperimentConfigFile {
  name: string;
  valid: boolean;
  n_cells?: number | null;
  error?: string | null;
}

export interface ExperimentCreateRequest {
  config?: Record<string, unknown>;
  config_file?: string;
}
