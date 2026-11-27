import { PageHeader } from "@/components/layout/PageHeader";
import { StageNotice } from "@/components/layout/StageNotice";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/state/States";

export default function Settings() {
  return (
    <>
      <PageHeader title="Settings" description="Solver defaults, attribution constants and environment configuration." />
      <Card>
        <CardContent className="p-0">
          <EmptyState title="Settings not yet editable" description="Solver time limits, worker counts and diagnosis budgets are currently read from backend environment variables. Editing them from the interface lands with the solver integration phase." />
        </CardContent>
      </Card>
      <div className="mt-4">
        <StageNotice>Attribution constants are modelling assumptions rather than tuning knobs. Changing them changes the incidence vector and potentially the selected repair, so every evaluation records the constants it used.</StageNotice>
      </div>
    </>
  );
}
