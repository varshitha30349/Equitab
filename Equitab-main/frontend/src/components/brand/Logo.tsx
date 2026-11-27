import { cn } from "@/lib/utils";

/**
 * EQUITAB wordmark. The mark is three constraint nodes resting on a fulcrum:
 * connected constraints above, balance below. Drawn, not imported — no
 * third-party or copyrighted artwork.
 */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cn("h-7 w-7", className)} aria-hidden="true">
      <path d="M6 9.5 L16 5 L26 9.5" stroke="#2563EB" strokeWidth="1.75" fill="none" strokeLinecap="round" />
      <path d="M6 9.5 L16 14 L26 9.5" stroke="#06B6D4" strokeWidth="1.5" fill="none" strokeLinecap="round" opacity="0.85" />
      <circle cx="6" cy="9.5" r="2.4" fill="#2563EB" />
      <circle cx="16" cy="5" r="2.4" fill="#7C3AED" />
      <circle cx="26" cy="9.5" r="2.4" fill="#06B6D4" />
      <path d="M16 14 L16 21" stroke="#173B67" strokeWidth="1.75" strokeLinecap="round" />
      <path d="M8 21 L24 21" stroke="#173B67" strokeWidth="2" strokeLinecap="round" />
      <path d="M16 21 L11 27 L21 27 Z" fill="#173B67" opacity="0.18" />
    </svg>
  );
}

export function Logo({
  className,
  showSubtitle = false,
}: {
  className?: string;
  showSubtitle?: boolean;
}) {
  return (
    <div className={cn("flex items-center gap-2.5", className)}>
      <LogoMark />
      <div className="leading-none">
        <div className="text-base font-bold tracking-tight text-foreground">
          EQUITAB
        </div>
        {showSubtitle && (
          <div className="mt-1 text-2xs text-muted-foreground">
            Equitable Conflict Repair
          </div>
        )}
      </div>
    </div>
  );
}
