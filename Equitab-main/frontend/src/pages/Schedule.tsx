import { PageHeader } from "@/components/layout/PageHeader";
import { StageNotice } from "@/components/layout/StageNotice";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/state/States";

export default function Schedule() {
  return (
    <>
      <PageHeader title="Schedule" description="Time, room and instructor assignment for the active variant, together with the sectioning decision that depends on it." />
      <Card>
        <CardContent className="p-0">
          <EmptyState title="No schedule computed" description="A schedule appears once the joint model has been solved for the active variant. Time, room and student-section assignments are decided together, not in sequence." />
        </CardContent>
      </Card>
      <div className="mt-4">
        <StageNotice>Whether two classes clash for a student depends on both the time assignment and the sectioning decision, so the conflict graph is an output of the model rather than an input to it.</StageNotice>
      </div>
    </>
  );
}
