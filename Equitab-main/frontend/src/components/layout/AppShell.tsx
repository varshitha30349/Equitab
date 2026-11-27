import { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  Activity,
  BarChart3,
  Bell,
  CalendarRange,
  CircleUser,
  Database,
  FlaskConical,
  LayoutDashboard,
  Menu,
  Scale,
  Settings,
  Stethoscope,
  Wrench,
  X,
} from "lucide-react";
import { Logo } from "@/components/brand/Logo";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { ErrorBoundary } from "@/components/state/ErrorBoundary";
import { useReadiness } from "@/hooks/useApi";
import { cn } from "@/lib/utils";

const NAV = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { to: "/instances", label: "Instances", icon: Database },
  { to: "/schedule", label: "Schedule", icon: CalendarRange },
  { to: "/diagnosis", label: "Diagnosis", icon: Stethoscope },
  { to: "/repairs", label: "Repairs", icon: Wrench },
  { to: "/equity", label: "Equity", icon: Scale },
  { to: "/experiments", label: "Experiments", icon: FlaskConical },
  { to: "/analytics", label: "Analytics", icon: BarChart3 },
  { to: "/settings", label: "Settings", icon: Settings },
] as const;

function SolverStatusPill() {
  const { data, isLoading, isError } = useReadiness();

  if (isLoading) {
    return <Badge variant="neutral">Checking services…</Badge>;
  }
  if (isError || !data) {
    return (
      <Badge variant="danger">
        <Activity className="h-3 w-3" aria-hidden="true" />
        API unreachable
      </Badge>
    );
  }

  const variant =
    data.status === "ok" ? "success" : data.status === "degraded" ? "warning" : "danger";
  const down = data.dependencies.filter((d) => d.status !== "ok").map((d) => d.name);

  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <span>
            <Badge variant={variant} className="whitespace-nowrap">
              <Activity className="h-3 w-3" aria-hidden="true" />
              <span className="hidden sm:inline">
                {data.status === "ok" ? "All services up" : `Degraded (${down.length})`}
              </span>
              <span className="sr-only sm:hidden">
                {data.status === "ok" ? "All services up" : "Services degraded"}
              </span>
            </Badge>
          </span>
        </TooltipTrigger>
        <TooltipContent>
          <ul className="space-y-1">
            {data.dependencies.map((d) => (
              <li key={d.name} className="flex items-center justify-between gap-4">
                <span className="font-mono text-2xs">{d.name}</span>
                <span
                  className={cn(
                    "text-2xs font-medium",
                    d.status === "ok" ? "text-success" : "text-destructive",
                  )}
                >
                  {d.status}
                </span>
              </li>
            ))}
          </ul>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

function Breadcrumbs() {
  const { pathname } = useLocation();
  const parts = pathname.split("/").filter(Boolean);
  const crumbs = parts.length ? parts : ["dashboard"];
  return (
    <nav aria-label="Breadcrumb" className="min-w-0">
      <ol className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <li className="font-medium text-foreground">EQUITAB</li>
        {crumbs.map((c, i) => (
          <li key={`${c}-${i}`} className="flex items-center gap-1.5">
            <span aria-hidden="true">/</span>
            <span className={cn("capitalize", i === crumbs.length - 1 && "text-foreground")}>
              {c.length > 18 ? `${c.slice(0, 8)}…${c.slice(-6)}` : c}
            </span>
          </li>
        ))}
      </ol>
    </nav>
  );
}

function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav className="flex-1 space-y-0.5 px-3 py-4" aria-label="Main">
      {NAV.map(({ to, label, icon: Icon }) => (
        <NavLink
          key={to}
          to={to}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors",
              isActive
                ? "bg-primary/10 text-primary"
                : "text-slate-300 hover:bg-white/5 hover:text-white",
            )
          }
        >
          <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span className="truncate">{label}</span>
        </NavLink>
      ))}
    </nav>
  );
}

export function AppShell() {
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <div className="min-h-screen bg-background">
      {/* Desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-60 flex-col bg-navy lg:flex">
        <div className="flex h-14 items-center px-5">
          <Logo className="[&_div.text-base]:text-white" />
        </div>
        <Separator className="bg-white/10" />
        <SidebarNav />
        <div className="px-5 pb-5">
          <p className="text-2xs leading-relaxed text-slate-400">
            Minimal-correction-set diagnosis and equitable repair for joint course
            timetabling and student sectioning.
          </p>
        </div>
      </aside>

      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div
            className="absolute inset-0 bg-navy/60"
            onClick={() => setMobileOpen(false)}
            aria-hidden="true"
          />
          <aside className="absolute inset-y-0 left-0 flex w-64 flex-col bg-navy">
            <div className="flex h-14 items-center justify-between px-5">
              <Logo className="[&_div.text-base]:text-white" />
              <Button
                variant="ghost"
                size="icon"
                onClick={() => setMobileOpen(false)}
                aria-label="Close navigation"
                className="text-slate-300 hover:bg-white/10 hover:text-white"
              >
                <X />
              </Button>
            </div>
            <Separator className="bg-white/10" />
            <SidebarNav onNavigate={() => setMobileOpen(false)} />
          </aside>
        </div>
      )}

      <div className="lg:pl-60">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-border bg-card/90 px-4 backdrop-blur sm:px-6">
          <Button
            variant="ghost"
            size="icon"
            className="lg:hidden"
            onClick={() => setMobileOpen(true)}
            aria-label="Open navigation"
          >
            <Menu />
          </Button>
          <Breadcrumbs />
          <div className="ml-auto flex items-center gap-2">
            <SolverStatusPill />
            <Button variant="ghost" size="icon" aria-label="Notifications">
              <Bell />
            </Button>
            <Button variant="ghost" size="icon" aria-label="Account">
              <CircleUser />
            </Button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1400px] px-4 py-6 sm:px-6 lg:px-8">
          <ErrorBoundary>
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}
