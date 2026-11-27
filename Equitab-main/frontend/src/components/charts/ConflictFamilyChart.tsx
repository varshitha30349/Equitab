import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AXIS, FAMILY_COLOR } from "@/lib/charts";
import { CONSTRAINT_FAMILY_LABEL, type ConstraintFamily } from "@/types/api";
import { ChartFrame } from "./ChartFrame";

interface Row {
  family: ConstraintFamily;
  label: string;
  count: number;
}

function toRows(dist: Record<string, number>): Row[] {
  return (Object.keys(CONSTRAINT_FAMILY_LABEL) as ConstraintFamily[])
    .map((family) => ({
      family,
      label: CONSTRAINT_FAMILY_LABEL[family],
      count: dist[family] ?? 0,
    }))
    .filter((r) => r.count > 0)
    .sort((a, b) => b.count - a.count);
}

function FamilyTooltip({ active, payload }: any) {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload as Row;
  return (
    <div className="rounded-md border border-border bg-popover px-3 py-2 shadow-raised">
      <p className="text-xs font-semibold text-foreground">{row.label}</p>
      <p className="numeric mt-0.5 text-xs text-muted-foreground">
        {row.count} constraint{row.count === 1 ? "" : "s"} in conflicts
      </p>
    </div>
  );
}

/**
 * Horizontal bar, one mark per relaxable family. Direct value labels are
 * required, not decorative: the cyan mark falls below 3:1 against the surface,
 * and a visible label is the relief for that.
 */
export function ConflictFamilyChart({ distribution }: { distribution: Record<string, number> }) {
  const rows = toRows(distribution);

  return (
    <ChartFrame
      title="Conflict composition by constraint family"
      description="Which relaxable families appear inside extracted minimal unsatisfiable subsets."
      hasData={rows.length > 0}
      emptyTitle="No conflicts extracted yet"
      emptyDescription="Run diagnosis on an infeasible variant. Families appear here once a minimal unsatisfiable subset exists."
    >
      <div className="h-[220px]">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 44, bottom: 4, left: 4 }}>
            <CartesianGrid horizontal={false} stroke={AXIS.stroke} />
            <XAxis type="number" tick={AXIS.tick} axisLine={false} tickLine={false} allowDecimals={false} />
            <YAxis
              type="category"
              dataKey="label"
              width={112}
              tick={AXIS.tick}
              axisLine={false}
              tickLine={false}
            />
            <Tooltip content={<FamilyTooltip />} cursor={{ fill: "rgba(15,23,42,0.04)" }} />
            <Bar dataKey="count" radius={[0, 4, 4, 0]} barSize={18} isAnimationActive={false}>
              {rows.map((r) => (
                <Cell key={r.family} fill={FAMILY_COLOR[r.family]} />
              ))}
              <LabelList
                dataKey="count"
                position="right"
                className="numeric"
                fill="#0F172A"
                fontSize={11}
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartFrame>
  );
}
