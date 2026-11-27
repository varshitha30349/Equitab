/**
 * Shared primitives for the experiment console.
 *
 * Two rules are enforced here rather than left to each caller:
 *
 *   `Stat` renders a null as an em dash, never as 0, and appends the number of
 *   records an aggregate was measured from when that is fewer than the number
 *   of records in the row. An average over three of five runs reads as one.
 *
 *   `Flags` renders the honesty markers — truncated, non-exhaustive,
 *   synthetic — beside the number they qualify, so a caveat cannot be read
 *   separately from the figure it applies to.
 */
import type { ReactNode } from "react";
import { AlertTriangle, FlaskConical, Timer } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { AggregateRow, AggregateStat } from "@/types/api";

/** An unmeasured value. Never substitute a zero. */
export const EMPTY = "—";

export function num(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return EMPTY;
  return value.toFixed(digits);
}

export function statOf(
  row: AggregateRow,
  metric: string,
  digits = 2,
  which: "mean" | "median" | "min" | "max" = "mean",
): { text: string; measured: number; partial: boolean } {
  const value = row[metric] as AggregateStat | undefined;
  if (!value || !value.n_measured) {
    return { text: EMPTY, measured: 0, partial: true };
  }
  return {
    text: num(value[which] ?? null, digits),
    measured: value.n_measured,
    partial: value.n_measured < row.n_records,
  };
}

export function Stat({
  row,
  metric,
  digits = 2,
  which = "mean",
}: {
  row: AggregateRow;
  metric: string;
  digits?: number;
  which?: "mean" | "median" | "min" | "max";
}) {
  const s = statOf(row, metric, digits, which);
  return (
    <span className="numeric whitespace-nowrap">
      {s.text}
      {s.partial && s.measured > 0 && (
        <span
          className="ml-1 text-[10px] text-muted-foreground"
          title={`measured on ${s.measured} of ${row.n_records} records; the others did not produce this value`}
        >
          ({s.measured}/{row.n_records})
        </span>
      )}
    </span>
  );
}

export function Flags({ row }: { row: AggregateRow }) {
  return (
    <span className="inline-flex flex-wrap gap-1">
      {row.any_truncated && (
        <Badge
          variant="warning"
          title="A time or candidate budget was hit. Cardinalities here are observed minima, not minima."
        >
          <Timer className="h-3 w-3" aria-hidden="true" />
          truncated
        </Badge>
      )}
      {row.any_non_exhaustive && (
        <Badge
          variant="warning"
          title="Correction-set enumeration did not exhaust the hitting sets, so the candidate set is a subset of the minimal correction sets."
        >
          <AlertTriangle className="h-3 w-3" aria-hidden="true" />
          not exhaustive
        </Badge>
      )}
      {!row.benchmark && (
        <Badge
          variant="neutral"
          title="Not every contributing record came from an ITC-2019 benchmark file. This is not a benchmark result."
        >
          <FlaskConical className="h-3 w-3" aria-hidden="true" />
          synthetic
        </Badge>
      )}
    </span>
  );
}

export function Table({
  head,
  children,
  className,
}: {
  head: string[];
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("overflow-x-auto", className)}>
      <table className="w-full text-xs">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground">
            {head.map((h) => (
              <th key={h} className="whitespace-nowrap px-3 py-2 font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">{children}</tbody>
      </table>
    </div>
  );
}

export function Cell({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return <td className={cn("px-3 py-2 align-top", className)}>{children}</td>;
}

export function StatusChip({
  status,
  count,
}: {
  status: string;
  count: number;
}) {
  const variant: "success" | "danger" | "neutral" | "warning" =
    status === "completed"
      ? "success"
      : status === "error"
        ? "danger"
        : status === "feasible_no_repair_needed"
          ? "neutral"
          : "warning";
  return (
    <Badge variant={variant} title={`${count} record(s) with status ${status}`}>
      {status.replace(/_/g, " ")} {count}
    </Badge>
  );
}
