import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  CircleHelp,
  Gauge,
  Layers,
  Scale,
  Timer,
  Users,
  Wrench,
} from "lucide-react";
import { PageHeader } from "@/components/layout/PageHeader";
import { StageNotice } from "@/components/layout/StageNotice";
import { MetricCard } from "@/components/metrics/MetricCard";
import { ConflictFamilyChart } from "@/components/charts/ConflictFamilyChart";
import { IncidenceChart } from "@/components/charts/IncidenceChart";
import { RunTimelineChart } from "@/components/charts/RunTimelineChart";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/state/States";
import { useDashboard } from "@/hooks/useApi";
import { fmt, fmtSeconds } from "@/lib/utils";
import type { FeasibilityStatus } from "@/types/api";

function FeasibilityBadge({ status }: { status: FeasibilityStatus }) {
  if (status === "feasible") {
    return (
      <Badge variant="success">
        <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
        Feasible
      </Badge>
    );
  }
  if (status === "infeasible") {
    return (
      <Badge variant="danger">
        <AlertTriangle className="h-3 w-3" aria-hidden="true" />
        Infeasible
      </Badge>
    );
  }
  return (
    <Badge variant="neutral">
      <CircleHelp className="h-3 w-3" aria-hidden="true" />
      Not determined
    </Badge>
  );
}

export default function Dashboard() {
  const { data, isLoading, isError, error, refetch } = useDashboard();

  if (isError) {
    return (
      <>
        <PageHeader title="Dashboard" />
        <Card>
          <ErrorState message={(error as Error).message} onRetry={() => refetch()} />
        </Card>
      </>
    );
  }

  const hasInstance = Boolean(data?.instance);

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="Current state of the diagnosis and repair pipeline. Values appear only once a solver run has produced them; a dash means not computed."
        actions={data ? <FeasibilityBadge status={data.feasibility} /> : null}
      />

      {!isLoading && !hasInstance && (
        <Card className="mb-6">
          <EmptyState
            title="No instance loaded"
            description="Load an ITC-2019 instance or generate a synthetic one to begin. Nothing on this page is populated until a real instance has been parsed."
            icon={<Layers className="h-5 w-5" aria-hidden="true" />}
          />
        </Card>
      )}

      <section aria-label="Instance scale" className="mb-4">
        <h2 className="section-label mb-2">Instance</h2>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <MetricCard
            label="Students"
            value={fmt(data?.n_students)}
            icon={<Users className="h-4 w-4" />}
            loading={isLoading}
          />
          <MetricCard
            label="Courses"
            value={fmt(data?.n_courses)}
            icon={<BookOpen className="h-4 w-4" />}
            loading={isLoading}
          />
          <MetricCard
            label="Classes"
            value={fmt(data?.n_classes)}
            icon={<Layers className="h-4 w-4" />}
            loading={isLoading}
          />
          <MetricCard
            label="Co-eligible class pairs"
            value={fmt(data?.n_conflict_pairs)}
            hint="Only these pairs can produce a student clash"
            icon={<Gauge className="h-4 w-4" />}
            tone="accent"
            loading={isLoading}
          />
        </div>
      </section>

      <section aria-label="Diagnosis and repair" className="mb-4">
        <h2 className="section-label mb-2">Diagnosis and repair</h2>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <MetricCard
            label="Minimal conflicts"
            value={fmt(data?.n_conflicts)}
            hint="Minimal unsatisfiable subsets extracted"
            icon={<AlertTriangle className="h-4 w-4" />}
            tone="warning"
            loading={isLoading}
          />
          <MetricCard
            label="Repair candidates"
            value={fmt(data?.n_repair_candidates)}
            hint="Minimal correction sets generated"
            icon={<Wrench className="h-4 w-4" />}
            loading={isLoading}
          />
          <MetricCard
            label="Worst-case incidence"
            value={fmt(data?.worst_incidence, 2)}
            hint="Burden borne by the most affected student"
            icon={<Scale className="h-4 w-4" />}
            tone="danger"
            loading={isLoading}
          />
          <MetricCard
            label="OWA value"
            value={fmt(data?.owa_value, 3)}
            hint="Equitable aggregation of the incidence vector"
            icon={<Scale className="h-4 w-4" />}
            tone="accent"
            loading={isLoading}
          />
        </div>
      </section>

      <section aria-label="Cost and runtime" className="mb-6">
        <h2 className="section-label mb-2">Cost and runtime</h2>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <MetricCard
            label="Repair cost"
            value={fmt(data?.repair_cost, 1)}
            hint="Efficiency objective at the repaired optimum"
            loading={isLoading}
          />
          <MetricCard
            label="Total solver time"
            value={fmtSeconds(data?.solver_seconds)}
            icon={<Timer className="h-4 w-4" />}
            loading={isLoading}
          />
          <MetricCard
            label="Active variant"
            value={data?.variant?.label ?? "—"}
            hint={
              data?.variant
                ? `${data.variant.induction_method} · seed ${data.variant.seed}`
                : "No induced variant"
            }
            loading={isLoading}
          />
          <MetricCard
            label="Source"
            value={data?.instance?.source ?? "—"}
            hint={data?.instance?.name}
            loading={isLoading}
          />
        </div>
      </section>

      <div className="mb-6 grid gap-4 lg:grid-cols-2">
        <ConflictFamilyChart distribution={data?.conflict_family_distribution ?? {}} />
        <IncidenceChart records={[]} />
      </div>

      <div className="mb-6 grid gap-4 lg:grid-cols-2">
        <RunTimelineChart runs={data?.recent_runs ?? []} />

        <Card>
          <CardHeader>
            <CardTitle>Recent solver runs</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {isLoading ? (
              <SkeletonRows rows={4} />
            ) : data?.recent_runs?.length ? (
              <ul className="divide-y divide-border">
                {data.recent_runs.map((run) => (
                  <li key={run.id} className="flex items-center gap-3 px-5 py-2.5">
                    <Badge
                      variant={
                        run.status === "succeeded"
                          ? "success"
                          : run.status === "failed" || run.status === "timeout"
                            ? "danger"
                            : run.status === "running"
                              ? "default"
                              : "neutral"
                      }
                    >
                      {run.status}
                    </Badge>
                    <span className="text-xs font-medium capitalize text-foreground">
                      {run.stage}
                    </span>
                    <span className="numeric ml-auto text-xs text-muted-foreground">
                      {fmtSeconds(run.wall_seconds)}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState
                title="No runs recorded"
                description="Solver runs appear here once the pipeline has been executed against a variant."
                icon={<Timer className="h-5 w-5" aria-hidden="true" />}
              />
            )}
          </CardContent>
        </Card>
      </div>

      <StageNotice>
        This dashboard reads live values from the API and shows a dash wherever the
        pipeline has not produced one. No figure on this page is a placeholder or a
        sample. Metrics populate as the solver integration phase lands the parse,
        diagnose, repair and equity tasks.
      </StageNotice>
    </>
  );
}
