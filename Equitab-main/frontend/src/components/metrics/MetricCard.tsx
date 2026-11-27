import type { ReactNode } from "react";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export interface MetricCardProps {
  label: string;
  /** Pre-formatted. Pass "—" when the value has not been computed. */
  value: string;
  unit?: string;
  hint?: string;
  icon?: ReactNode;
  tone?: "default" | "success" | "warning" | "danger" | "accent";
  loading?: boolean;
  badge?: string;
  className?: string;
}

const toneRing: Record<NonNullable<MetricCardProps["tone"]>, string> = {
  default: "text-primary bg-primary/10",
  success: "text-success bg-success/10",
  warning: "text-[hsl(38_92%_32%)] bg-warning/15",
  danger: "text-destructive bg-destructive/10",
  accent: "text-[hsl(188_94%_28%)] bg-accent/15",
};

export function MetricCard({
  label,
  value,
  unit,
  hint,
  icon,
  tone = "default",
  loading = false,
  badge,
  className,
}: MetricCardProps) {
  const notComputed = value === "—";
  return (
    <Card className={cn("p-4", className)}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <p className="section-label truncate">{label}</p>
          {loading ? (
            <Skeleton className="mt-2 h-7 w-20" />
          ) : (
            <p className="mt-1.5 flex items-baseline gap-1">
              <span
                className={cn(
                  "numeric text-2xl font-semibold",
                  notComputed ? "text-muted-foreground" : "text-foreground",
                )}
              >
                {value}
              </span>
              {unit && !notComputed && (
                <span className="text-xs font-medium text-muted-foreground">{unit}</span>
              )}
            </p>
          )}
          {hint && <p className="mt-1 text-2xs leading-relaxed text-muted-foreground">{hint}</p>}
        </div>
        {icon && (
          <div className={cn("shrink-0 rounded-md p-2", toneRing[tone])} aria-hidden="true">
            {icon}
          </div>
        )}
      </div>
      {badge && (
        <div className="mt-3">
          <Badge variant="neutral">{badge}</Badge>
        </div>
      )}
    </Card>
  );
}
