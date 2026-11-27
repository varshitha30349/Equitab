import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AXIS, CATEGORICAL } from "@/lib/charts";
import type { IncidenceRecord } from "@/types/api";
import { ChartFrame } from "./ChartFrame";

interface Bucket {
  bucket: string;
  students: number;
  lower: number;
  upper: number;
}

/** Equal-width histogram of per-student repair burden. */
export function toBuckets(records: IncidenceRecord[], bins = 12): Bucket[] {
  if (records.length === 0) return [];
  const values = records.map((r) => r.burden);
  const min = Math.min(...values);
  const max = Math.max(...values);
  if (max === min) {
    return [{ bucket: min.toFixed(2), students: records.length, lower: min, upper: max }];
  }
  const width = (max - min) / bins;
  const counts = new Array<number>(bins).fill(0);
  for (const v of values) {
    const idx = Math.min(bins - 1, Math.floor((v - min) / width));
    counts[idx] += 1;
  }
  return counts.map((students, i) => {
    const lower = min + i * width;
    const upper = lower + width;
    return { bucket: lower.toFixed(1), students, lower, upper };
  });
}

function IncidenceTooltip({ active, payload }: any) {
  if (!active || !payload?.length) return null;
  const b = payload[0].payload as Bucket;
  return (
    <div className="rounded-md border border-border bg-popover px-3 py-2 shadow-raised">
      <p className="numeric text-xs font-semibold text-foreground">
        {b.lower.toFixed(2)} – {b.upper.toFixed(2)} burden
      </p>
      <p className="numeric mt-0.5 text-xs text-muted-foreground">
        {b.students} student{b.students === 1 ? "" : "s"}
      </p>
    </div>
  );
}

/**
 * The distribution this framework exists to make visible. Two repairs of equal
 * total burden can produce very different shapes here, and that difference is
 * what the equity objective acts on.
 */
export function IncidenceChart({ records }: { records: IncidenceRecord[] }) {
  const buckets = toBuckets(records);

  return (
    <ChartFrame
      title="Repair burden distribution"
      description="Per-student incidence under the selected repair. A tall left bar with a long thin tail means burden is concentrated on a few students."
      hasData={buckets.length > 0}
      emptyTitle="No incidence computed yet"
      emptyDescription="Incidence is attributed once a repair candidate has been generated and evaluated. Attribution constants are stated assumptions and are recorded with each evaluation."
    >
      <div className="h-[220px]">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={buckets} margin={{ top: 8, right: 8, bottom: 4, left: 4 }}>
            <CartesianGrid vertical={false} stroke={AXIS.stroke} />
            <XAxis
              dataKey="bucket"
              tick={AXIS.tick}
              axisLine={false}
              tickLine={false}
              label={{
                value: "repair burden",
                position: "insideBottom",
                offset: -2,
                fill: "#64748B",
                fontSize: 10,
              }}
            />
            <YAxis tick={AXIS.tick} axisLine={false} tickLine={false} allowDecimals={false} />
            <Tooltip content={<IncidenceTooltip />} cursor={{ fill: "rgba(15,23,42,0.04)" }} />
            <Bar
              dataKey="students"
              fill={CATEGORICAL[0]}
              radius={[4, 4, 0, 0]}
              isAnimationActive={false}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartFrame>
  );
}
