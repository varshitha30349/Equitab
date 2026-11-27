import type { RunProgress } from "@/types/api";
import { Badge } from "@/components/ui/badge";

const READABLE: Record<string, string> = {
  queued: "Queued",
  loading_instance: "Loading instance",
  solving: "Solving",
  diagnosis: "Diagnosis",
  persisting_conflicts: "Saving conflicts",
  generating_repairs: "Generating repairs",
  evaluating_repair_cost: "Measuring repair cost",
  calculating_incidence: "Calculating incidence",
  evaluating_equity: "Evaluating equity",
  succeeded: "Completed",
  timeout: "Timed out",
  failed: "Failed",
};

function readable(stage?: string | null): string {
  if (!stage) return "—";
  const [head, tail] = stage.split(":");
  if (tail) return `${READABLE[head] ?? head}: ${tail.replace(/_/g, " ")}`;
  return READABLE[stage] ?? stage.replace(/_/g, " ");
}

export function ProgressBar({ progress }: { progress: RunProgress }) {
  const pct = progress.progress_percent ?? 0;
  const running = progress.status === "running" || progress.status === "queued";
  const failed = progress.status === "failed";
  const timedOut = progress.status === "timeout";

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <Badge
          variant={failed ? "danger" : timedOut ? "warning" : running ? "default" : "success"}
        >
          {progress.status}
        </Badge>
        <span className="text-xs text-muted-foreground">
          {readable(progress.progress_stage)}
        </span>
        <span className="numeric ml-auto text-xs text-muted-foreground">{pct}%</span>
      </div>
      <div
        className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div
          className={
            failed
              ? "h-full bg-destructive transition-all"
              : timedOut
                ? "h-full bg-warning transition-all"
                : "h-full bg-primary transition-all"
          }
          style={{ width: `${pct}%` }}
        />
      </div>
      {progress.error_message && (
        <p className="text-2xs leading-relaxed text-destructive">{progress.error_message}</p>
      )}
    </div>
  );
}
