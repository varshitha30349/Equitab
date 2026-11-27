/**
 * Chart parameters for EQUITAB.
 *
 * The categorical order below was validated with the dataviz palette checker
 * (light surface): lightness band PASS, chroma floor PASS, CVD separation PASS
 * (worst adjacent pair ΔE 19.3 protan / 17.0 tritan), normal-vision floor PASS
 * (ΔE 23.3). Cyan #06B6D4 carries a contrast warning at 2.36:1, so marks using
 * it must also be direct-labelled — which the family chart does.
 *
 * Hues are assigned in fixed order and never cycled. Status colours are
 * reserved for state and are never reused as a series colour.
 */
import type { ConstraintFamily } from "@/types/api";

export const CATEGORICAL = ["#2563EB", "#06B6D4", "#7C3AED", "#DB2777"] as const;

export const FAMILY_COLOR: Record<ConstraintFamily, string> = {
  course_demand: CATEGORICAL[0],
  room_capacity: CATEGORICAL[1],
  class_limit: CATEGORICAL[2],
  availability: CATEGORICAL[3],
};

export const STATUS_COLOR = {
  feasible: "#10B981",
  infeasible: "#EF4444",
  unknown: "#64748B",
  warning: "#F59E0B",
} as const;

export const AXIS = {
  stroke: "#E2E8F0",
  tick: { fill: "#64748B", fontSize: 11 },
} as const;

export const SEQUENTIAL_BLUE = [
  "#DBEAFE",
  "#BFDBFE",
  "#93C5FD",
  "#60A5FA",
  "#3B82F6",
  "#2563EB",
  "#1D4ED8",
] as const;
