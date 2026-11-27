import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { BarChart3 } from "lucide-react";
import { PageHeader } from "@/components/layout/PageHeader";
import { StageNotice } from "@/components/layout/StageNotice";
import { MetricCard } from "@/components/metrics/MetricCard";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/state/States";
import { useRuns } from "@/hooks/useApi";
import { AXIS, CATEGORICAL } from "@/lib/charts";
import { fmt, fmtSeconds } from "@/lib/utils";

interface Row {
  label: string;
  level1: number;
  level2: number;
}

function GranularityTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border border-border bg-popover px-3 py-2 shadow-raised">
      <p className="text-xs font-semibold text-foreground">{label}</p>
      {payload.map((p: any) => (
        <p key={p.dataKey} className="numeric mt-0.5 text-xs text-muted-foreground">
          {p.dataKey === "level1" ? "Level 1 (course)" : "Level 2 (student)"}:{" "}
          {p.value.toFixed(2)} s
        </p>
      ))}
    </div>
  );
}

export default function Analytics() {
  const { data: runs, isLoading, isError, error, refetch } = useRuns(undefined, 100);

  const diagnosisRuns = (runs ?? []).filter(
    (r) => r.stage === "diagnose" && r.level_1_seconds !== null,
  );

  const rows: Row[] = diagnosisRuns
    .slice()
    .reverse()
    .map((r, i) => ({
      label: `#${i + 1}`,
      level1: r.level_1_seconds ?? 0,
      level2: r.level_2_seconds ?? 0,
    }));

  const completed = (runs ?? []).filter((r) => r.wall_seconds !== null);
  const totalSeconds = completed.reduce((a, r) => a + (r.wall_seconds ?? 0), 0);
  const timeouts = (runs ?? []).filter((r) => r.status === "timeout").length;

  return (
    <>
      <PageHeader
        title="Analytics"
        description="Cross-run measurements: where diagnosis time goes, and how the two-level strategy divides it."
      />

      {isError ? (
        <Card>
          <ErrorState message={(error as Error).message} onRetry={() => refetch()} />
        </Card>
      ) : isLoading ? (
        <Card>
          <SkeletonRows rows={5} />
        </Card>
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <MetricCard label="Runs recorded" value={fmt(runs?.length)} />
            <MetricCard label="Completed" value={fmt(completed.length)} />
            <MetricCard
              label="Total solver time"
              value={fmtSeconds(completed.length ? totalSeconds : null)}
            />
            <MetricCard
              label="Timed out"
              value={fmt(timeouts)}
              tone={timeouts > 0 ? "warning" : "default"}
              hint="Reported as timeouts, never folded into failures"
            />
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Two-level diagnosis: time per stage</CardTitle>
              <p className="text-xs text-muted-foreground">
                Level 1 diagnoses at course granularity; level 2 refines to student
                granularity inside the implicated courses only.
              </p>
            </CardHeader>
            <CardContent>
              {rows.length === 0 ? (
                <EmptyState
                  title="No two-level diagnosis recorded"
                  description="Run a diagnosis with the two-level strategy to populate this comparison."
                  icon={<BarChart3 className="h-5 w-5" aria-hidden="true" />}
                />
              ) : (
                <div className="h-[260px]">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={rows} margin={{ top: 8, right: 8, bottom: 4, left: 4 }}>
                      <CartesianGrid vertical={false} stroke={AXIS.stroke} />
                      <XAxis dataKey="label" tick={AXIS.tick} axisLine={false} tickLine={false} />
                      <YAxis
                        tick={AXIS.tick}
                        axisLine={false}
                        tickLine={false}
                        label={{
                          value: "seconds",
                          angle: -90,
                          position: "insideLeft",
                          fill: "#64748B",
                          fontSize: 10,
                        }}
                      />
                      <Tooltip
                        content={<GranularityTooltip />}
                        cursor={{ fill: "rgba(15,23,42,0.04)" }}
                      />
                      <Legend
                        wrapperStyle={{ fontSize: 11, color: "#64748B" }}
                        formatter={(v) =>
                          v === "level1" ? "Level 1 (course)" : "Level 2 (student)"
                        }
                      />
                      <Bar
                        dataKey="level1"
                        stackId="t"
                        fill={CATEGORICAL[0]}
                        isAnimationActive={false}
                      />
                      <Bar
                        dataKey="level2"
                        stackId="t"
                        fill={CATEGORICAL[1]}
                        radius={[4, 4, 0, 0]}
                        isAnimationActive={false}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Run ledger</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              {!runs?.length ? (
                <EmptyState
                  title="No runs recorded"
                  description="Every pipeline execution appears here with the parameters needed to reproduce it."
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-border text-left">
                        <th className="section-label px-5 py-2.5">Stage</th>
                        <th className="section-label px-5 py-2.5">Status</th>
                        <th className="section-label px-5 py-2.5">Granularity</th>
                        <th className="section-label px-5 py-2.5 text-right">Relaxables</th>
                        <th className="section-label px-5 py-2.5 text-right">Calls</th>
                        <th className="section-label px-5 py-2.5 text-right">Runtime</th>
                        <th className="section-label px-5 py-2.5">Solver</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {runs.slice(0, 25).map((r) => (
                        <tr key={r.id} className="hover:bg-muted/40">
                          <td className="px-5 py-2.5 capitalize">{r.stage}</td>
                          <td className="px-5 py-2.5">{r.status}</td>
                          <td className="px-5 py-2.5">{r.granularity ?? "—"}</td>
                          <td className="numeric px-5 py-2.5 text-right">
                            {fmt(r.n_relaxables)}
                          </td>
                          <td className="numeric px-5 py-2.5 text-right">
                            {fmt(r.solver_calls)}
                          </td>
                          <td className="numeric px-5 py-2.5 text-right">
                            {fmtSeconds(r.wall_seconds)}
                          </td>
                          <td className="numeric px-5 py-2.5 text-2xs text-muted-foreground">
                            {r.solver_name} {r.solver_version}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      <div className="mt-4">
        <StageNotice>
          Every run records the solver identity and version, worker count, time limit and
          seed, so any measurement here can be reproduced. Runs that timed out are
          retained in these aggregates rather than filtered out — removing them would
          bias every comparison.
        </StageNotice>
      </div>
    </>
  );
}
