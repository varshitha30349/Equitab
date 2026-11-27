import { useEffect, useState } from "react";
import { AlertTriangle, Layers, Stethoscope } from "lucide-react";
import { PageHeader } from "@/components/layout/PageHeader";
import { StageNotice } from "@/components/layout/StageNotice";
import { MetricCard } from "@/components/metrics/MetricCard";
import { ProgressBar } from "@/components/pipeline/ProgressBar";
import { RunPicker } from "@/components/pipeline/RunPicker";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/state/States";
import {
  useDiagnosisSummary,
  useRunProgress,
  useRunsByStage,
} from "@/hooks/useApi";
import { fmt, fmtSeconds } from "@/lib/utils";
import { CONSTRAINT_FAMILY_LABEL, type ConstraintFamily } from "@/types/api";

export default function Diagnosis() {
  const { data: runs, isLoading, isError, error, refetch } = useRunsByStage("diagnose");
  const [selected, setSelected] = useState<string | undefined>();

  useEffect(() => {
    if (!selected && runs?.length) setSelected(runs[0].id);
  }, [runs, selected]);

  const { data: progress } = useRunProgress(selected);
  const { data: summary, isLoading: loadingSummary } = useDiagnosisSummary(
    progress && progress.status !== "queued" && progress.status !== "running"
      ? selected
      : undefined,
  );

  return (
    <>
      <PageHeader
        title="Diagnosis"
        description="Minimal unsatisfiable subsets explaining why a variant admits no feasible solution, rendered in course, section and room terms."
      />

      {isError ? (
        <Card>
          <ErrorState message={(error as Error).message} onRetry={() => refetch()} />
        </Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
          <Card className="h-fit">
            <CardHeader>
              <CardTitle>Diagnosis runs</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              {isLoading ? (
                <SkeletonRows rows={4} />
              ) : (
                <RunPicker
                  runs={runs ?? []}
                  selected={selected}
                  onSelect={setSelected}
                  emptyLabel="No diagnosis has been run yet."
                />
              )}
            </CardContent>
          </Card>

          <div className="space-y-4">
            {progress && (
              <Card>
                <CardContent className="pt-5">
                  <ProgressBar progress={progress} />
                </CardContent>
              </Card>
            )}

            {!selected ? (
              <Card>
                <EmptyState
                  title="No run selected"
                  description="Choose a diagnosis run, or start one from an infeasible variant."
                  icon={<Stethoscope className="h-5 w-5" aria-hidden="true" />}
                />
              </Card>
            ) : loadingSummary ? (
              <Card>
                <SkeletonRows rows={5} />
              </Card>
            ) : summary ? (
              <>
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  <MetricCard
                    label="Level 1 conflict"
                    value={fmt(summary.level_1_mus_size)}
                    unit="constraints"
                    hint="Course granularity"
                  />
                  <MetricCard
                    label="Level 1 runtime"
                    value={fmtSeconds(summary.level_1_runtime)}
                  />
                  <MetricCard
                    label="Level 2 conflict"
                    value={fmt(summary.level_2_mus_size)}
                    unit="constraints"
                    hint="Student refinement"
                    tone="accent"
                  />
                  <MetricCard
                    label="Level 2 runtime"
                    value={fmtSeconds(summary.level_2_runtime)}
                    tone="accent"
                  />
                </div>

                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  <MetricCard label="Total runtime" value={fmtSeconds(summary.total_runtime)} />
                  <MetricCard label="Solver calls" value={fmt(summary.solver_calls)} />
                  <MetricCard label="Method" value={summary.method ?? "—"} />
                  <MetricCard
                    label="Implicated courses"
                    value={fmt(summary.implicated_courses?.length)}
                    hint={summary.implicated_courses?.join(", ")}
                  />
                </div>

                {summary.conflicts.length === 0 ? (
                  <Card>
                    <EmptyState
                      title="No conflict recorded"
                      description={
                        summary.status === "succeeded"
                          ? "The variant was feasible, so there was nothing to diagnose. That is a real answer, not a failure."
                          : "This run did not produce a minimal unsatisfiable subset."
                      }
                      icon={<Layers className="h-5 w-5" aria-hidden="true" />}
                    />
                  </Card>
                ) : (
                  summary.conflicts.map((conflict) => (
                    <Card key={conflict.id}>
                      <CardHeader className="flex-row items-start justify-between space-y-0">
                        <div>
                          <CardTitle>
                            Conflict — level {conflict.level ?? "?"}
                          </CardTitle>
                          <p className="mt-1 text-xs text-muted-foreground">
                            Solver core of{" "}
                            <span className="numeric">{fmt(conflict.core_size)}</span>{" "}
                            minimised to a{" "}
                            <span className="numeric">{conflict.mus_size}</span>-constraint
                            minimal unsatisfiable subset.
                          </p>
                        </div>
                        <Badge variant="warning">
                          <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                          {conflict.mus_size}
                        </Badge>
                      </CardHeader>
                      <CardContent className="p-0">
                        <ul className="divide-y divide-border">
                          {conflict.members.map((m, i) => (
                            <li key={`${m.relaxable_key}-${i}`} className="px-5 py-2.5">
                              <div className="flex items-start gap-2.5">
                                <Badge variant="neutral" className="mt-0.5 shrink-0">
                                  {CONSTRAINT_FAMILY_LABEL[m.family as ConstraintFamily] ??
                                    m.family}
                                </Badge>
                                <span className="text-xs leading-relaxed text-foreground">
                                  {m.description}
                                </span>
                              </div>
                            </li>
                          ))}
                        </ul>
                      </CardContent>
                    </Card>
                  ))
                )}
              </>
            ) : (
              <Card>
                <EmptyState
                  title="Run still in progress"
                  description="Results appear once the run completes. Progress is polled from the server."
                />
              </Card>
            )}
          </div>
        </div>
      )}

      <div className="mt-4">
        <StageNotice>
          Granularity controls explanation size and repair resolution at the same time,
          and they trade against each other. Course granularity yields small, legible
          conflicts; student granularity yields the per-student detail the equity model
          needs but scales far worse. The two-level strategy diagnoses coarse, then
          refines inside the implicated courses only — both stages are measured
          separately above.
        </StageNotice>
      </div>
    </>
  );
}
