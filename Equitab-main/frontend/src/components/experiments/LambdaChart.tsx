/**
 * The lambda sweep.
 *
 * Two series on one axis pair: the OWA value the equity operator minimises,
 * and the worst-case incidence it does NOT minimise. They are plotted together
 * because they can move in opposite directions — a decreasing-weight OWA is
 * not the max operator, so it will accept a higher maximum for a lower tail
 * mass — and plotting only the first would hide that.
 *
 * Points are drawn, not just a line, because there are five lambda values and
 * nothing is interpolated between them. No trend line is fitted: monotonicity
 * is not assumed.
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

interface Point {
  lambda: number;
  owa: number | null;
  worst: number | null;
  total: number | null;
  cardinality: number | null;
  truncated: boolean;
}

function metric(row: AggregateRow, name: string): number | null {
  const s = row[name] as AggregateStat | undefined;
  return s && s.n_measured ? (s.mean ?? null) : null;
}

export function toPoints(rows: AggregateRow[]): Point[] {
  return rows
    .filter((r) => r.lambda_value !== undefined)
    .map((r) => ({
      lambda: r.lambda_value as number,
      owa: metric(r, "owa_value"),
      worst: metric(r, "worst_incidence"),
      total: metric(r, "total_incidence"),
      cardinality: metric(r, "selected_cardinality"),
      truncated: r.any_truncated,
    }))
    .sort((a, b) => a.lambda - b.lambda);
}

function LambdaTooltip({ active, payload }: any) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload as Point;
  const fmt = (v: number | null) => (v === null ? "—" : v.toFixed(4));
  return (
    <div className="rounded-md border border-border bg-popover px-3 py-2 shadow-raised">
      <p className="numeric text-xs font-semibold text-foreground">λ = {p.lambda}</p>
      <p className="numeric mt-1 text-xs text-muted-foreground">OWA {fmt(p.owa)}</p>
      <p className="numeric text-xs text-muted-foreground">worst γ {fmt(p.worst)}</p>
      <p className="numeric text-xs text-muted-foreground">total γ {fmt(p.total)}</p>
      <p className="numeric text-xs text-muted-foreground">
        |Γ| {p.cardinality === null ? "—" : p.cardinality.toFixed(2)}
      </p>
      {p.truncated && (
        <p className="mt-1 text-2xs text-[hsl(38_92%_32%)]">
          budget-truncated: |Γ| is an observed minimum
        </p>
      )}
    </div>
  );
}

export function LambdaChart({ rows }: { rows: AggregateRow[] }) {
  const points = toPoints(rows);
  return (
    <ChartFrame
      title="Equity weight sweep"
      description="OWA against worst-case incidence as λ rises. They need not move together: the decreasing-weight operator can accept a higher maximum burden in exchange for a lighter tail."
      hasData={points.length > 0}
      emptyTitle="No λ-indexed records"
      emptyDescription="Only the proposed method carries λ in its objective. Baselines are run once with λ recorded as null, which is why they do not appear here."
    >
      <div className="h-[240px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ top: 8, right: 12, bottom: 16, left: 4 }}>
            <CartesianGrid vertical={false} stroke={AXIS.stroke} />
            <XAxis
              dataKey="lambda"
              type="number"
              domain={[0, 1]}
              ticks={[0, 0.25, 0.5, 0.75, 1]}
              tick={AXIS.tick}
              axisLine={false}
              tickLine={false}
              label={{
                value: "λ (equity weight)",
                position: "insideBottom",
                offset: -8,
                fill: "#64748B",
                fontSize: 10,
              }}
            />
            <YAxis tick={AXIS.tick} axisLine={false} tickLine={false} />
            <Tooltip content={<LambdaTooltip />} />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            <Line
              type="linear"
              dataKey="owa"
              name="OWA (minimised)"
              stroke={CATEGORICAL[0]}
              strokeWidth={2}
              dot={{ r: 3 }}
              connectNulls={false}
              isAnimationActive={false}
            />
            <Line
              type="linear"
              dataKey="worst"
              name="worst-case incidence (not minimised)"
              stroke={CATEGORICAL[2]}
              strokeWidth={2}
              dot={{ r: 3 }}
              connectNulls={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </ChartFrame>
  );
}
