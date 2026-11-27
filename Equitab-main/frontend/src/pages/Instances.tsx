import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Database, Loader2, Plus, Upload } from "lucide-react";
import { api } from "@/lib/api";
import { PageHeader } from "@/components/layout/PageHeader";
import { StageNotice } from "@/components/layout/StageNotice";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/state/States";
import { useInstances } from "@/hooks/useApi";
import { fmt } from "@/lib/utils";

export default function Instances() {
  const { data, isLoading, isError, error, refetch } = useInstances();
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [message, setMessage] = useState<
    { kind: "ok" | "error"; text: string } | null
  >(null);

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["instances"] });
    queryClient.invalidateQueries({ queryKey: ["dashboard"] });
  };

  const generate = useMutation({
    mutationFn: () =>
      api.createSynthetic({
        name: `synthetic-${new Date().toISOString().slice(11, 19)}`,
        n_courses: 4,
        sections_per_course: 2,
        n_students: 20,
        courses_per_student: 2,
        n_rooms: 3,
        room_capacity: 20,
        class_limit: 20,
        n_periods: 5,
        seed: Math.floor(Math.random() * 1000),
      }),
    onSuccess: (res) => {
      setMessage({
        kind: "ok",
        text: `Generated ${res.name}: ${res.summary.students} students, ${res.summary.classes} classes, ${res.parse_warnings.length} schema warnings.`,
      });
      invalidate();
    },
    onError: (err: Error) => setMessage({ kind: "error", text: err.message }),
  });

  const upload = useMutation({
    mutationFn: (file: File) => api.uploadInstance(file),
    onSuccess: (res) => {
      setMessage({
        kind: "ok",
        text:
          res.parse_warnings.length === 0
            ? `Imported ${res.name}. No schema warnings — the ITC-2019 format assumptions held.`
            : `Imported ${res.name} with ${res.parse_warnings.length} schema warning(s); see the instance page.`,
      });
      invalidate();
    },
    onError: (err: Error) => setMessage({ kind: "error", text: err.message }),
  });

  return (
    <>
      <PageHeader
        title="Instances"
        description="Timetabling instances available to the pipeline. ITC-2019 is the primary benchmark; synthetic instances are development and scaling aids and are never reported as experimental findings."
        actions={
          <>
            <input
              ref={fileRef}
              type="file"
              accept=".xml,application/xml,text/xml"
              className="sr-only"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) upload.mutate(file);
                e.target.value = "";
              }}
            />
            <Button
              variant="outline"
              size="sm"
              onClick={() => fileRef.current?.click()}
              disabled={upload.isPending}
            >
              {upload.isPending ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <Upload aria-hidden="true" />
              )}
              Upload XML
            </Button>
            <Button
              size="sm"
              onClick={() => generate.mutate()}
              disabled={generate.isPending}
            >
              {generate.isPending ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <Plus aria-hidden="true" />
              )}
              Generate synthetic
            </Button>
          </>
        }
      />

      {message && (
        <div
          className={
            message.kind === "ok"
              ? "mb-4 rounded-lg border border-success/30 bg-success/5 px-4 py-2.5 text-xs text-foreground"
              : "mb-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-xs text-destructive"
          }
          role="status"
        >
          {message.text}
        </div>
      )}

      <Card>
        <CardContent className="p-0">
          {isLoading ? (
            <SkeletonRows rows={5} />
          ) : isError ? (
            <ErrorState message={(error as Error).message} onRetry={() => refetch()} />
          ) : data && data.items.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-left">
                    <th className="section-label px-5 py-2.5">Name</th>
                    <th className="section-label px-5 py-2.5">Source</th>
                    <th className="section-label px-5 py-2.5 text-right">Students</th>
                    <th className="section-label px-5 py-2.5 text-right">Classes</th>
                    <th className="section-label px-5 py-2.5 text-right">Pairs</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {data.items.map((inst) => (
                    <tr key={inst.id} className="hover:bg-muted/40">
                      <td className="px-5 py-2.5">
                        <Link to={`/instances/${inst.id}`} className="font-medium text-primary hover:underline">
                          {inst.name}
                        </Link>
                      </td>
                      <td className="px-5 py-2.5">
                        <Badge variant="neutral">{inst.source}</Badge>
                      </td>
                      <td className="numeric px-5 py-2.5 text-right">{fmt(inst.n_students)}</td>
                      <td className="numeric px-5 py-2.5 text-right">{fmt(inst.n_classes)}</td>
                      <td className="numeric px-5 py-2.5 text-right">{fmt(inst.n_conflict_pairs)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyState
              title="No instances yet"
              description="Upload an ITC-2019 instance file, or generate a deterministic synthetic one to exercise the pipeline."
              icon={<Database className="h-5 w-5" aria-hidden="true" />}
            />
          )}
        </CardContent>
      </Card>

      <div className="mt-4">
        <StageNotice>
          Upload runs the ITC-2019 parser and records the output of its schema validator.
          A malformed document is rejected with a specific reason rather than silently
          accepted. An empty warning list is the only evidence that the format
          assumptions held for a given file, so it is shown on the instance detail page
          rather than hidden. Synthetic instances are development and scaling aids and
          are never reported as experimental findings.
        </StageNotice>
      </div>
    </>
  );
}
