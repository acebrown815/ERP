"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { Card, CardContent, CardDescription, CardHeader, CardTitle, Skeleton } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { DevSearchesToday, GithubSettings } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const choiceLabel = (v: string) => (v === "off" ? "No limit" : `${v} ${v === "1" ? "search" : "searches"}`);

/** GitHub → Settings: how GitHub is searched, for everyone. Administrators change it. */
export default function GithubSettingsPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["dev-search", "settings"], queryFn: () => api.get<GithubSettings>("/dev-search/settings") });
  const today = useQuery({ queryKey: ["dev-search", "searches-today"], queryFn: () => api.get<DevSearchesToday>("/dev-search/searches-today") });
  const [perDay, setPerDay] = useState("");
  const [error, setError] = useState<string | undefined>();
  useEffect(() => {
    if (q.data) setPerDay(q.data.searches_per_day);
  }, [q.data]);

  const save = useMutation({
    mutationFn: () => api.put<GithubSettings>("/dev-search/settings", { searches_per_day: perDay }),
    onSuccess: (updated) => {
      qc.setQueryData(["dev-search", "settings"], updated);
      qc.invalidateQueries({ queryKey: ["dev-search", "searches-today"] });
      setError(undefined);
      toast.success("GitHub settings saved");
    },
    onError: (err) => {
      if (err instanceof ApiError) setError(Object.values(err.fieldErrors())[0] ?? err.message);
      toast.error(err instanceof ApiError ? err.message : "Could not save");
    },
  });

  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!q.data) return <Skeleton className="h-64 w-full" />;
  const editable = q.data.can_edit;
  const t = today.data;

  return (
    <>
      <PageHeader
        title="GitHub Settings"
        description={editable ? "Applies to everyone's GitHub searches." : "Only an administrator can change these settings."}
      />
      <Card className="max-w-2xl">
        <CardHeader>
          <CardTitle>Searches per day</CardTitle>
          <CardDescription>
            How many new searches may be started per day, everyone together, so GitHub isn&apos;t searched too often.
            Resuming a stopped search doesn&apos;t count. The day starts at midnight in the company time zone.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            className="flex flex-col gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <FormField id="searches_per_day" label="New searches per day" error={error}>
              <Select id="searches_per_day" value={perDay} disabled={!editable} onChange={(e) => setPerDay(e.target.value)}>
                {q.data.choices.map((v) => (
                  <option key={v} value={v}>{choiceLabel(v)}</option>
                ))}
              </Select>
            </FormField>
            {t && (
              <p className="text-sm text-muted-foreground">
                Today: {t.used} started
                {t.limit !== null && `, ${t.left} left`}
                {t.limit !== null && t.left === 0 && ` · new searches can start again ${formatDateTime(t.resets_at)}`}
              </p>
            )}
            {editable && (
              <div>
                <Button type="submit" disabled={save.isPending || perDay === q.data.searches_per_day}>Save</Button>
              </div>
            )}
          </form>
        </CardContent>
      </Card>
    </>
  );
}
