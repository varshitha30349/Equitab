import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AXIS, CATEGORICAL } from "@/lib/charts";
import type { SolverRun } from "@/types/api";
import { ChartFrame } from "./ChartFrame";

interface Point {
  label: string;
  seconds: number;
  stage: string;
  status: string;
}

function toPoints(runs: SolverRun[]): Point[] {
  return runs
    .filter((r) => r.wall_seconds !== null && r.wall_seconds !== undefined)
    .slice()
    .reverse()
    .map((r, i) => ({
      label: `#${i + 1}`,
      seconds: r.wall_seconds as number,
      stage: r.stage,
      status: r.status,
    }));
}

function RunTooltip({ active, payload }: any) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload as Point;
  return (
    <div className="rounded-md border border-border bg-popover px-3 py-2 shadow-raised">
      <p className="text-xs font-semibold capitalize text-foreground">{p.stage}</p>
      <p className="numeric mt-0.5 text-xs text-muted-foreground">
        {p.seconds.toFixed(1)} s · {p.status}
      </p>
    </div>
  );
}

/** Single series, so no legend box — the title names it. */
export function RunTimelineChart({ runs }: { runs: SolverRun[] }) {
  const points = toPoints(runs);

  return (
    <ChartFrame
      title="Solver runtime across recent runs"
      description="Wall-clock seconds per completed run, oldest to newest."
      hasData={points.length > 1}
      emptyTitle="Not enough completed runs"
      emptyDescription="Runtime appears once at least two runs have finished and recorded a wall-clock measurement."
    >
      <div className="h-[220px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ top: 8, right: 12, bottom: 4, left: 4 }}>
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
            <Tooltip content={<RunTooltip />} cursor={{ stroke: AXIS.stroke }} />
            <Line
              type="monotone"
              dataKey="seconds"
              stroke={CATEGORICAL[0]}
              strokeWidth={2}
              dot={{ r: 4, strokeWidth: 2, fill: "#FFFFFF" }}
              activeDot={{ r: 6 }}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </ChartFrame>
  );
}
