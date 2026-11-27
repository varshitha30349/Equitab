import { Info } from "lucide-react";

/** Used wherever a view's data depends on the solver integration phase.
 *  States plainly that nothing is shown rather than showing invented numbers. */
export function StageNotice({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-3 rounded-lg border border-border bg-muted/50 px-4 py-3">
      <Info className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
      <p className="text-xs leading-relaxed text-muted-foreground">{children}</p>
    </div>
  );
}
