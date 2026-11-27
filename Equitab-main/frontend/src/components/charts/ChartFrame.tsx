import type { ReactNode } from "react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/state/States";

export function ChartFrame({
  title,
  description,
  hasData,
  emptyTitle,
  emptyDescription,
  children,
  aside,
}: {
  title: string;
  description?: string;
  hasData: boolean;
  emptyTitle: string;
  emptyDescription: string;
  children: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-4 space-y-0">
        <div className="min-w-0">
          <CardTitle>{title}</CardTitle>
          {description && <CardDescription>{description}</CardDescription>}
        </div>
        {aside}
      </CardHeader>
      <CardContent>
        {hasData ? (
          children
        ) : (
          <EmptyState title={emptyTitle} description={emptyDescription} />
        )}
      </CardContent>
    </Card>
  );
}
