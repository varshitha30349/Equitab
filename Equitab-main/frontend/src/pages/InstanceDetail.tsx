import { useParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { PageHeader } from "@/components/layout/PageHeader";
import { MetricCard } from "@/components/metrics/MetricCard";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { EmptyState, ErrorState, LoadingState } from "@/components/state/States";
import { useInstance, useVariants } from "@/hooks/useApi";
import { fmt } from "@/lib/utils";

export default function InstanceDetail() {
  const { id } = useParams<{ id: string }>();
  const { data, isLoading, isError, error, refetch } = useInstance(id);
  const { data: variants } = useVariants(id);

  if (isLoading) return <LoadingState label="Loading instance" />;
  if (isError)
    return <ErrorState message={(error as Error).message} onRetry={() => refetch()} />;
  if (!data) return null;

  const warnings = data.parse_warnings ?? [];

  return (
    <>
      <PageHeader
        title={data.name}
        description={data.description ?? "No description recorded for this instance."}
        actions={<Badge variant="neutral">{data.source}</Badge>}
      />

      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-5">
        <MetricCard label="Students" value={fmt(data.n_students)} />
        <MetricCard label="Courses" value={fmt(data.n_courses)} />
        <MetricCard label="Classes" value={fmt(data.n_classes)} />
        <MetricCard label="Rooms" value={fmt(data.n_rooms)} />
        <MetricCard
          label="Student–class vars"
          value={fmt(data.n_student_class_vars)}
          hint="Restricted to requested courses"
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Schema validation</CardTitle>
          </CardHeader>
          <CardContent>
            {warnings.length === 0 ? (
              <div className="flex items-start gap-2.5 text-sm">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" aria-hidden="true" />
                <p className="text-xs leading-relaxed text-muted-foreground">
                  No warnings. The ITC-2019 format assumptions held for this file.
                </p>
              </div>
            ) : (
              <ul className="space-y-2">
                {warnings.map((w, i) => (
                  <li key={i} className="flex items-start gap-2.5">
                    <AlertTriangle
                      className="mt-0.5 h-4 w-4 shrink-0 text-[hsl(38_92%_40%)]"
                      aria-hidden="true"
                    />
                    <span className="text-xs leading-relaxed text-muted-foreground">{w}</span>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Induced variants</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {variants && variants.length > 0 ? (
              <ul className="divide-y divide-border">
                {variants.map((v) => (
                  <li key={v.id} className="flex items-center gap-3 px-5 py-2.5">
                    <span className="text-xs font-medium">{v.label}</span>
                    <span className="numeric text-2xs text-muted-foreground">
                      {v.induction_method}
                      {v.induction_parameter !== null && v.induction_parameter !== undefined
                        ? ` β=${v.induction_parameter.toFixed(3)}`
                        : ""}
                    </span>
                    <Badge
                      className="ml-auto"
                      variant={
                        v.feasibility === "infeasible"
                          ? "danger"
                          : v.feasibility === "feasible"
                            ? "success"
                            : "neutral"
                      }
                    >
                      {v.feasibility}
                    </Badge>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState
                title="No variants"
                description="Benchmark instances are feasible by construction. Infeasible variants are produced deliberately by capacity tightening or demand broadening."
              />
            )}
          </CardContent>
        </Card>
      </div>
    </>
  );
}
