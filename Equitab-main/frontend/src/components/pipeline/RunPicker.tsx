import type { SolverRun } from "@/types/api";
import { Badge } from "@/components/ui/badge";
import { cn, fmtSeconds } from "@/lib/utils";

const STATUS_VARIANT: Record<
  string,
  "success" | "danger" | "warning" | "neutral" | "default"
> = {
  succeeded: "success",
  failed: "danger",
  timeout: "warning",
  running: "default",
  queued: "neutral",
  cancelled: "neutral",
};

export function RunPicker({
  runs,
  selected,
  onSelect,
  emptyLabel,
}: {
  runs: SolverRun[];
  selected?: string;
  onSelect: (id: string) => void;
  emptyLabel: string;
}) {
  if (runs.length === 0) {
    return <p className="px-5 py-4 text-xs text-muted-foreground">{emptyLabel}</p>;
  }
  return (
    <ul className="max-h-[420px] divide-y divide-border overflow-y-auto">
      {runs.map((run) => (
        <li key={run.id}>
          <button
            type="button"
            onClick={() => onSelect(run.id)}
            className={cn(
              "flex w-full items-center gap-2 px-5 py-2.5 text-left transition-colors hover:bg-muted/50",
              selected === run.id && "bg-primary/5",
            )}
          >
            <Badge variant={STATUS_VARIANT[run.status] ?? "neutral"}>{run.status}</Badge>
            <span className="numeric truncate text-2xs text-muted-foreground">
              {run.id.slice(0, 8)}
            </span>
            {run.granularity && (
              <span className="text-2xs text-muted-foreground">{run.granularity}</span>
            )}
            <span className="numeric ml-auto text-2xs text-muted-foreground">
              {fmtSeconds(run.wall_seconds)}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}
