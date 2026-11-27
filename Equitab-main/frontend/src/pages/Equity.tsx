import { useEffect, useState } from "react";
import { Scale } from "lucide-react";
import { PageHeader } from "@/components/layout/PageHeader";
import { StageNotice } from "@/components/layout/StageNotice";
import { MetricCard } from "@/components/metrics/MetricCard";
import { IncidenceChart } from "@/components/charts/IncidenceChart";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/state/States";
import {
  useDashboard,
  useEquityDetail,
  useIncidence,
  useInstanceRepairs,
} from "@/hooks/useApi";
import { cn, fmt } from "@/lib/utils";

/** PoER is never rendered as NaN or infinity. A zero baseline is reported as
 *  undefined, with the machine-readable status behind it. */
function poerLabel(value?: number | null, status?: string | null): string {
  if (value !== null && value !== undefined) return `${(value * 100).toFixed(2)} %`;
  if (status === "undefined_zero_baseline") return "undefined";
  return "—";
}

export default function Equity() {
  const { data: dashboard } = useDashboard();
  const instanceId = dashboard?.instance?.id;
  const { data: repairs, isLoading, isError, error, refetch } =
    useInstanceRepairs(instanceId);
  const [selected, setSelected] = useState<string | undefined>();

  useEffect(() => {
    if (!selected && repairs?.length) setSelected(repairs[0].id);
  }, [repairs, selected]);

  const { data: incidence } = useIncidence(selected);
  const { data: evaluations } = useEquityDetail(selected);

  const affected = incidence?.filter((i) => i.burden > 0) ?? [];
  const current = evaluations?.[0];

  return (
    <>
      <PageHeader
        title="Equity"
        description="Per-student repair incidence, ordered weighted averaging over it, and the efficiency forgone when burden is distributed more evenly."
      />

      {isError ? (
        <Card>
          <ErrorState message={(error as Error).message} onRetry={() => refetch()} />
        </Card>
      ) : isLoading ? (
        <Card>
          <SkeletonRows rows={5} />
        </Card>
      ) : !repairs?.length ? (
        <Card>
          <EmptyState
            title="No repair to evaluate"
            description="Incidence is attributed to a specific repair candidate. Generate repairs first, then evaluate equity against one."
            icon={<Scale className="h-5 w-5" aria-hidden="true" />}
          />
        </Card>
      ) : (
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>Repair candidate</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              <ul className="divide-y divide-border">
                {repairs.map((r) => (
                  <li key={r.id}>
                    <button
                      type="button"
                      onClick={() => setSelected(r.id)}
                      className={cn(
                        "flex w-full items-center gap-3 px-5 py-2.5 text-left transition-colors hover:bg-muted/50",
                        selected === r.id && "bg-primary/5",
                      )}
                    >
                      <Badge variant="neutral">#{r.ordinal}</Badge>
                      <span className="text-xs">
                        {r.cardinality} constraint{r.cardinality === 1 ? "" : "s"} relaxed
                      </span>
                      <span className="numeric ml-auto text-2xs text-muted-foreground">
                        cost {fmt(r.repair_cost, 2)} · worst {fmt(r.worst_incidence, 2)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>

          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <MetricCard
              label="Students bearing burden"
              value={incidence ? `${affected.length}` : "—"}
              hint={incidence ? `of ${incidence.length} total` : undefined}
            />
            <MetricCard
              label="Worst-case incidence"
              value={fmt(current?.worst_case_incidence, 3)}
              tone="danger"
            />
            <MetricCard
              label="Total incidence"
              value={fmt(current?.total_incidence, 2)}
            />
            <MetricCard
              label="Gini (secondary)"
              value={fmt(current?.gini, 3)}
              hint="Reported, never optimised against"
            />
          </div>

          <IncidenceChart records={incidence ?? []} />

          <Card>
            <CardHeader>
              <CardTitle>Efficiency–equity trade-off</CardTitle>
              <p className="text-xs text-muted-foreground">
                Combined objective (1−λ)·Z_eff + λ·OWA(γ) across the λ sweep.
              </p>
            </CardHeader>
            <CardContent className="p-0">
              {!evaluations?.length ? (
                <EmptyState
                  title="No equity evaluation"
                  description="Run an equity evaluation against this repair to populate the λ sweep."
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-border text-left">
                        <th className="section-label px-5 py-2.5">λ</th>
                        <th className="section-label px-5 py-2.5 text-right">Z_eff</th>
                        <th className="section-label px-5 py-2.5 text-right">OWA</th>
                        <th className="section-label px-5 py-2.5 text-right">Combined</th>
                        <th className="section-label px-5 py-2.5 text-right">Worst</th>
                        <th className="section-label px-5 py-2.5 text-right">PoER</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {evaluations.map((e) => (
                        <tr key={e.id} className="hover:bg-muted/40">
                          <td className="numeric px-5 py-2.5">
                            {e.lambda_value.toFixed(2)}
                          </td>
                          <td className="numeric px-5 py-2.5 text-right">
                            {fmt(e.efficiency_value, 3)}
                          </td>
                          <td className="numeric px-5 py-2.5 text-right">
                            {fmt(e.owa_value, 4)}
                          </td>
                          <td className="numeric px-5 py-2.5 text-right font-semibold">
                            {fmt(e.combined_value, 4)}
                          </td>
                          <td className="numeric px-5 py-2.5 text-right">
                            {fmt(e.worst_case_incidence, 3)}
                          </td>
                          <td className="numeric px-5 py-2.5 text-right">
                            {poerLabel(e.price_of_equitable_repair, e.poer_status)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>

          {current?.attribution_constants && (
            <Card>
              <CardHeader>
                <CardTitle>Attribution constants used</CardTitle>
                <p className="text-xs text-muted-foreground">
                  Modelling assumptions, recorded with the evaluation so sensitivity to
                  them can be reported.
                </p>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  {Object.entries(current.attribution_constants).map(([k, v]) => (
                    <div key={k}>
                      <p className="section-label">{k.replace(/_/g, " ")}</p>
                      <p className="numeric mt-0.5 text-sm">{v}</p>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}
        </div>
      )}

      <div className="mt-4">
        <StageNotice>
          Two repairs of identical total burden can fall very differently across students.
          The OWA operator with decreasing weights makes that difference actionable:
          uniform weights recover the mean, a (1,0,…,0) vector recovers the maximum, and
          the decreasing family interpolates between them. The price of equitable repair
          measures what shifting along it costs; a zero baseline is reported as undefined
          rather than as a number.
        </StageNotice>
      </div>
    </>
  );
}
