import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/state/States";

export default function NotFound() {
  return (
    <Card className="mt-10">
      <CardContent className="p-0">
        <EmptyState
          title="Page not found"
          description="That route does not exist in EQUITAB."
          action={
            <Button asChild size="sm">
              <Link to="/dashboard">Back to dashboard</Link>
            </Button>
          }
        />
      </CardContent>
    </Card>
  );
}
