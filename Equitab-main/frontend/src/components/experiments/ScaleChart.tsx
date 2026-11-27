/**
 * Diagnosis cost against instance size, one series per granularity.
 *
 * Cells that did not finish are NOT dropped. A granularity that exhausts its
 * budget at a given size has no runtime to plot, so its line stops — and the
 * table beside this chart names the status. Dropping those rows would turn a
 * negative result into a missing one and make the worst-scaling option look
 * like the best.
 */
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AXIS, CATEGORICAL } from "@/lib/charts";
import { ChartFrame } from "@/components/charts/ChartFrame";
import type { AggregateRow, AggregateStat } from "@/types/api";

const GRANULARITIES = ["course", "two_level", "student"] as const;
const COLOR: Record<string, string> = {
  course: CATEGORICAL[0],
  two_level: CATEGORICAL[2],
  student: CATEGORICAL[3],
};

interface Row {
  n_students: number;
  course: number | null;
  two_level: number | null;
  student: number | null;
  incomplete: string[];
}

function metric(row: AggregateRow, name: string): number | null {
  const s = row[name] as AggregateStat | undefined;
  return s && s.n_measured ? (s.mean ?? null) : null;
}

export function toRows(rows: AggregateRow[]): Row[] {
  const by = new Map<number, Row>();
  for (const r of rows) {
    const n = r.n_students;
    if (n === null || n === undefined) continue;
    const entry =
      by.get(n) ??
      ({ n_students: n, course: null, two_level: null, student: null, incomplete: [] } as Row);
    const gran = r.diagnosis_granularity ?? "";
    if ((GRANULARITIES as readonly string[]).includes(gran)) {
      (entry as unknown as Record<string, number | null>)[gran] = metric(
        r,
        "diagnosis_seconds",
      );
      const unfinished =
        (r.statuses.timeout ?? 0) + (r.statuses.infeasible_unrepaired ?? 0);
      if (unfinished > 0) entry.incomplete.push(gran);
    }
    by.set(n, entry);
  }
  return [...by.values()].sort((a, b) => a.n_students - b.n_students);
}

function ScaleTooltip({ active, payload }: any) {
  if (!active || !payload?.length) return null;
  const r = payload[0].payload as Row;
  const fmt = (v: number | null) => (v === null ? "—" : `${v.toFixed(1)} s`);
  return (
    <div className="rounded-md border border-border bg-popover px-3 py-2 shadow-raised">
      <p className="numeric text-xs font-semibold text-foreground">
        {r.n_students} students
      </p>
      <p className="numeric mt-1 text-xs text-muted-foreground">course {fmt(r.course)}</p>
      <p className="numeric text-xs text-muted-foreground">two-level {fmt(r.two_level)}</p>
      <p className="numeric text-xs text-muted-foreground">student {fmt(r.student)}</p>
      {r.incomplete.length > 0 && (
        <p className="mt-1 text-2xs text-[hsl(38_92%_32%)]">
          budget exhausted at this size: {r.incomplete.join(", ")}
        </p>
      )}
    </div>
  );
}

export function ScaleChart({ rows }: { rows: AggregateRow[] }) {
  const data = toRows(rows);
  return (
    <ChartFrame
      title="Diagnosis cost against size"
      description="Seconds spent isolating a conflict, by relaxable granularity. A line that stops did not finish inside its budget at that size; the table below names the status."
      hasData={data.length > 0}
      emptyTitle="No scale records"
      emptyDescription="A scale study needs the same method run at several instance sizes and granularities."
    >
      <div className="h-[240px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 12, bottom: 16, left: 4 }}>
            <CartesianGrid vertical={false} stroke={AXIS.stroke} />
            <XAxis
              dataKey="n_students"
              type="number"
              scale="log"
              domain={["dataMin", "dataMax"]}
              tick={AXIS.tick}
              axisLine={false}
              tickLine={false}
              label={{
                value: "students (log scale)",
                position: "insideBottom",
                offset: -8,
                fill: "#64748B",
                fontSize: 10,
              }}
            />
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
            <Tooltip content={<ScaleTooltip />} />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            {GRANULARITIES.map((g) => (
              <Line
                key={g}
                type="linear"
                dataKey={g}
                name={g.replace("_", "-")}
                stroke={COLOR[g]}
                strokeWidth={2}
                dot={{ r: 3 }}
                connectNulls={false}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </ChartFrame>
  );
}
