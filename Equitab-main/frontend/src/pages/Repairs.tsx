import { useEffect, useState } from "react";
import { CheckCircle2, ShieldQuestion, Wrench, XCircle } from "lucide-react";
import { PageHeader } from "@/components/layout/PageHeader";
import { StageNotice } from "@/components/layout/StageNotice";
import { MetricCard } from "@/components/metrics/MetricCard";
import { ProgressBar } from "@/components/pipeline/ProgressBar";
import { RunPicker } from "@/components/pipeline/RunPicker";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/state/States";
import { useRepairSummary, useRunProgress, useRunsByStage } from "@/hooks/useApi";
import { fmt, fmtSeconds } from "@/lib/utils";
import { CONSTRAINT_FAMILY_LABEL, type ConstraintFamily } from "@/types/api";

export default function Repairs() {
  const { data: runs, isLoading, isError, error, refetch } = useRunsByStage("repair");
  const [selected, setSelected] = useState<string | undefined>();

  useEffect(() => {
    if (!selected && runs?.length) setSelected(runs[0].id);
  }, [runs, selected]);

  const { data: progress } = useRunProgress(selected);
  const done = progress && progress.status !== "queued" && progress.status !== "running";
  const { data: summary, isLoading: loadingSummary } = useRepairSummary(
    done ? selected : undefined,
  );

  return (
    <>
      <PageHeader
        title="Repairs"
        description="Minimal correction sets — the space of admissible minimal repairs, obtained as minimal hitting sets of the extracted conflict family."
      />

      {isError ? (
        <Card>
          <ErrorState message={(error as Error).message} onRetry={() => refetch()} />
        </Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
          <Card className="h-fit">
            <CardHeader>
              <CardTitle>Repair runs</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              {isLoading ? (
                <SkeletonRows rows={4} />
              ) : (
                <RunPicker
                  runs={runs ?? []}
                  selected={selected}
                  onSelect={setSelected}
                  emptyLabel="No repair generation has been run yet."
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
                  description="Choose a repair run, or generate repairs from a diagnosed variant."
                  icon={<Wrench className="h-5 w-5" aria-hidden="true" />}
                />
              </Card>
            ) : loadingSummary ? (
              <Card>
                <SkeletonRows rows={5} />
              </Card>
            ) : summary ? (
              <>
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  <MetricCard label="Candidates" value={fmt(summary.candidates.length)} />
                  <MetricCard label="Solver calls" value={fmt(summary.solver_calls)} />
                  <MetricCard label="Runtime" value={fmtSeconds(summary.wall_seconds)} />
                  <MetricCard
                    label="Search ended"
                    value={summary.stop_reason?.replace(/_/g, " ") ?? "—"}
                    tone={summary.exhaustive ? "success" : "warning"}
                    hint={
                      summary.exhaustive
                        ? "Hitting-set search was exhausted"
                        : "Stopped on a budget — not complete enumeration"
                    }
                  />
                </div>

                {summary.candidates.length === 0 ? (
                  <Card>
                    <EmptyState
                      title="No repair candidate"
                      description={
                        summary.stop_reason === "instance_feasible"
                          ? "The variant was already feasible, so there was nothing to repair."
                          : `Generation stopped: ${summary.stop_reason?.replace(/_/g, " ")}.`
                      }
                    />
                  </Card>
                ) : (
                  summary.candidates.map((cand) => (
                    <Card key={cand.id}>
                      <CardHeader className="flex-row items-start justify-between space-y-0">
                        <div>
                          <CardTitle>Repair #{cand.ordinal}</CardTitle>
                          <p className="mt-1 text-xs text-muted-foreground">
                            Relaxing{" "}
                            <span className="numeric">{cand.cardinality}</span> constraint
                            {cand.cardinality === 1 ? "" : "s"} restores feasibility.
                          </p>
                        </div>
                        <div className="flex shrink-0 gap-1.5">
                          {cand.verified_feasible && (
                            <Badge variant="success">
                              <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                              feasible
                            </Badge>
                          )}
                          {cand.minimality_checked ? (
                            cand.verified_minimal ? (
                              <Badge variant="success">
                                <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                                minimal
                              </Badge>
                            ) : (
                              <Badge variant="danger">
                                <XCircle className="h-3 w-3" aria-hidden="true" />
                                not minimal
                              </Badge>
                            )
                          ) : (
                            <Badge variant="neutral">
                              <ShieldQuestion className="h-3 w-3" aria-hidden="true" />
                              unverified
                            </Badge>
                          )}
                        </div>
                      </CardHeader>
                      <CardContent className="space-y-3">
                        <div className="grid grid-cols-2 gap-3 text-xs md:grid-cols-4">
                          <div>
                            <p className="section-label">Repair cost</p>
                            <p className="numeric mt-0.5">{fmt(cand.repair_cost, 2)}</p>
                          </div>
                          <div>
                            <p className="section-label">Necessary</p>
                            <p className="numeric mt-0.5">{fmt(cand.necessary_count)}</p>
                          </div>
                          <div>
                            <p className="section-label">Redundant</p>
                            <p className="numeric mt-0.5">{fmt(cand.redundant_count)}</p>
                          </div>
                          <div>
                            <p className="section-label">Verification time</p>
                            <p className="numeric mt-0.5">
                              {fmtSeconds(cand.solver_seconds)}
                            </p>
                          </div>
                        </div>

                        <ul className="divide-y divide-border rounded-md border border-border">
                          {cand.members.map((m, i) => (
                            <li key={`${m.relaxable_key}-${i}`} className="px-4 py-2.5">
                              <div className="flex items-start gap-2.5">
                                <Badge variant="neutral" className="mt-0.5 shrink-0">
                                  {CONSTRAINT_FAMILY_LABEL[m.family as ConstraintFamily] ??
                                    m.family}
                                </Badge>
                                <span className="text-xs leading-relaxed">
                                  {m.description}
                                </span>
                              </div>
                            </li>
                          ))}
                        </ul>

                        {cand.cost_components && (
                          <p className="text-2xs text-muted-foreground">
                            Cost components:{" "}
                            {Object.entries(cand.cost_components)
                              .map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`)
                              .join(" · ")}
                          </p>
                        )}
                      </CardContent>
                    </Card>
                  ))
                )}
              </>
            ) : (
              <Card>
                <EmptyState
                  title="Run still in progress"
                  description="Candidates appear once generation completes."
                />
              </Card>
            )}
          </div>
        </div>
      )}

      <div className="mt-4">
        <StageNotice>
          Every candidate is verified before it is recorded: each member is restored in
          turn and the instance re-solved, so a constraint is marked necessary only when
          removing it genuinely restores infeasibility. A candidate whose verification
          did not run is shown as unverified, never as minimal. When the search stops on
          a budget rather than exhausting the hitting sets, that is stated — it is not
          complete enumeration.
        </StageNotice>
      </div>
    </>
  );
}
