"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, CircleX, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { AiSettings, AiTest } from "@/lib/types";

type Provider = AiSettings["provider"];
const PROVIDERS: Record<Provider, { label: string; keys: string; placeholder: string }> = {
  anthropic: { label: "Anthropic (Claude)", keys: "https://console.anthropic.com/settings/keys", placeholder: "sk-ant-…" },
  openai: { label: "OpenAI", keys: "https://platform.openai.com/api-keys", placeholder: "sk-…" },
};

/** Settings → AI: the AI service the app uses, e.g. to read weekly plans into the tasks they commit to. */
export default function AiSettingsPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["settings", "ai"], queryFn: () => api.get<AiSettings>("/settings/ai") });
  const [provider, setProvider] = useState<Provider>("anthropic");
  const [model, setModel] = useState("");
  const [key, setKey] = useState("");
  const [test, setTest] = useState<AiTest | null>(null);
  useEffect(() => {
    if (q.data) {
      setProvider(q.data.provider);
      setModel(q.data.model ?? "");
    }
  }, [q.data]);

  const save = useMutation({
    mutationFn: (removeKey?: boolean) =>
      api.put<AiSettings>("/settings/ai", {
        version: q.data?.version ?? null,
        provider,
        model: model.trim() || null,
        api_key: removeKey ? "" : key.trim() || null,
      }),
    onSuccess: (s) => {
      qc.setQueryData(["settings", "ai"], s);
      setKey("");
      setTest(null);
      toast.success(s.has_key ? "AI settings saved" : "AI is switched off");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not save"),
  });
  const check = useMutation({
    mutationFn: () => api.post<AiTest>("/settings/ai/test"),
    onSuccess: setTest,
    onError: (err) => toast.error(err instanceof ApiError ? err.errors[0]?.message ?? err.message : "Could not test"),
  });

  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const s = q.data;
  if (!s) return <TableSkeleton />;
  const switching = provider !== s.provider && s.has_key;
  const dirty = provider !== s.provider || (model.trim() || null) !== s.model || key.trim() !== "";

  return (
    <>
      <PageHeader
        title="AI"
        description="The AI service the app uses: to read each weekly plan into the tasks it commits to, and to summarise each person's recent weekly reports on their progress page."
      />
      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Sparkles className="size-4 text-primary" aria-hidden /> AI service
              {s.has_key ? <Badge variant="success">On</Badge> : <Badge variant="muted">Off</Badge>}
            </CardTitle>
            <CardDescription>Without a key, everything works as before: each line or bullet of a plan is one task.</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <FormField id="ai_provider" label="Provider">
              <Select id="ai_provider" value={provider} onChange={(e) => setProvider(e.target.value as Provider)}>
                {(Object.keys(PROVIDERS) as Provider[]).map((p) => <option key={p} value={p}>{PROVIDERS[p].label}</option>)}
              </Select>
            </FormField>
            <FormField
              id="ai_key"
              label="API key"
              hint={
                <>
                  {s.has_key && !switching ? <>Saved key ends in <span className="font-mono">…{s.key_hint}</span>; leave empty to keep it. </> : null}
                  {switching && <>A key belongs to one provider: enter a {PROVIDERS[provider].label} key. </>}
                  Create one at <a href={PROVIDERS[provider].keys} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">{PROVIDERS[provider].keys.replace("https://", "")}</a>.
                  It is stored on the server and never shown again.
                </>
              }
            >
              <Input id="ai_key" type="password" autoComplete="off" placeholder={s.has_key && !switching ? "••••••••" : PROVIDERS[provider].placeholder} value={key} onChange={(e) => setKey(e.target.value)} />
            </FormField>
            <FormField id="ai_model" label="Model" hint={`Leave empty for the default: ${s.default_models[provider]}.`}>
              <Input id="ai_model" placeholder={s.default_models[provider]} value={model} maxLength={100} onChange={(e) => setModel(e.target.value)} />
            </FormField>
            <div className="flex flex-wrap justify-end gap-2">
              {s.has_key && <Button variant="ghost" className="mr-auto text-destructive" loading={save.isPending && save.variables === true} onClick={() => save.mutate(true)}>Remove key</Button>}
              <Button variant="outline" disabled={!s.has_key || dirty} loading={check.isPending} onClick={() => check.mutate()}>Test</Button>
              <Button disabled={!dirty || (switching && !key.trim())} loading={save.isPending && save.variables !== true} onClick={() => save.mutate(false)}>Save</Button>
            </div>
            {test && (
              <div className={`rounded-md border p-3 text-sm ${test.ok ? "border-success/40 bg-success/5" : "border-destructive/40 bg-destructive/5"}`}>
                <p className="flex items-center gap-2 font-medium">
                  {test.ok ? <CircleCheck className="size-4 text-success" aria-hidden /> : <CircleX className="size-4 text-destructive" aria-hidden />}
                  {test.message}
                </p>
                {test.items.length > 0 && <ul className="mt-2 list-disc pl-5 text-muted-foreground">{test.items.map((i) => <li key={i}>{i}</li>)}</ul>}
              </div>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>What it does</CardTitle></CardHeader>
          <CardContent className="flex flex-col gap-3 text-sm text-muted-foreground">
            <p>When someone saves a weekly report, their <strong className="text-foreground">Plan for next week</strong> is sent to the AI, which lists the lines that commit to work, each one as written (a line listing several tasks stays one item): headings become context, not items.</p>
            <p>Next week, those are the items they mark as done, partly done or not done. A plan is read again only when it changes, and plans saved earlier are read the first time they&apos;re about to be marked.</p>
            <p>On a person&apos;s <strong className="text-foreground">progress page</strong> (theirs, and their reviewers&apos;), a summary of their last 8 weeks of reports: what&apos;s still open, what to focus on next, how they prioritise, and risks. It&apos;s made again only when their reports change; its first line also shows in the team view.</p>
            <p>The reports&apos; text (not people&apos;s names) is sent to the provider above. If the AI can&apos;t be reached, plans are read line by line, as without AI, and the summary waits.</p>
          </CardContent>
        </Card>
      </div>
    </>
  );
}
