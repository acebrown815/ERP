"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, CircleX, Sparkles, ThumbsDown, ThumbsUp } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { AiSettings, AiTest, AiUsage } from "@/lib/types";
import { formatDate, formatDateTime } from "@/lib/utils";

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
            <p>Reports also has the weekly <strong className="text-foreground">Company Brief</strong>, <strong className="text-foreground">Explain with AI</strong> on Watchlist findings, and <strong className="text-foreground">Ask the ERP</strong>, which answers questions from the same figures the pages show.</p>
            <p>The reports&apos; text (not people&apos;s names) is sent to the provider above. If the AI can&apos;t be reached, plans are read line by line, as without AI, and the summary waits.</p>
          </CardContent>
        </Card>
      </div>
      <Usage />
    </>
  );
}

const FEATURES: Record<string, string> = {
  company_brief: "Company Brief",
  group_brief: "Group Brief (department managers)",
  watchlist_explain: "Explain with AI (Watchlist)",
  ask: "Ask the ERP",
  company_analysis: "Weekly reports: company analysis",
  weekly_summary: "Weekly reports: progress summary",
  report_mentions: "Weekly reports: names mentioned",
  plan_items: "Weekly reports: plan items",
  other: "Other (such as the Test button)",
};
const feature = (f: string) => FEATURES[f] ?? f;
const usd = (v: string | number | null | undefined) => (v == null ? "—" : `$${Number(v).toFixed(Number(v) < 1 ? 4 : 2)}`);
const n = (v: number) => v.toLocaleString();

/** What the AI was asked, what it cost (an estimate from list prices), and how people rated its answers. */
function Usage() {
  const [days, setDays] = useState(30);
  const q = useQuery({ queryKey: ["settings", "ai", "usage", days], queryFn: () => api.get<AiUsage>("/settings/ai/usage", { days }) });
  const u = q.data;
  return (
    <Card className="mt-6">
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-2">
        <div>
          <CardTitle>Usage</CardTitle>
          <CardDescription>
            Every call to the AI since {u ? formatDate(u.since) : "…"}. Cost is an estimate from the provider&apos;s list prices; the provider&apos;s bill is the real figure.
          </CardDescription>
        </div>
        <Select aria-label="Period" className="w-auto" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[7, 30, 90, 365].map((d) => <option key={d} value={d}>Last {d} days</option>)}
        </Select>
      </CardHeader>
      <CardContent className="flex flex-col gap-6 text-sm">
        {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !u ? <TableSkeleton /> : (
          <>
            <div className="flex flex-wrap gap-x-8 gap-y-2">
              <p><span className="text-muted-foreground">Calls</span> <span className="tabular font-medium">{n(u.calls)}</span></p>
              <p><span className="text-muted-foreground">Failed</span> <span className="tabular font-medium">{n(u.failed)}</span></p>
              <p>
                <span className="text-muted-foreground">Estimated cost</span> <span className="tabular font-medium">{usd(u.cost_usd)}</span>
                {u.unpriced_calls > 0 && <span className="text-xs text-muted-foreground"> (plus {n(u.unpriced_calls)} calls to a model with no known price)</span>}
              </p>
            </div>
            {u.last_error && <p className="rounded-md border border-destructive/40 bg-destructive/5 p-2 text-xs text-destructive">Last error: {u.last_error}</p>}
            {u.features.length > 0 && (
              <Table>
                <THead>
                  <TR><TH>Feature</TH><TH className="text-right">Calls</TH><TH className="text-right">Failed</TH><TH className="text-right">Tokens in / out</TH><TH className="text-right">Avg time</TH><TH className="text-right">Cost</TH></TR>
                </THead>
                <TBody>
                  {u.features.map((f) => (
                    <TR key={f.feature}>
                      <TD>{feature(f.feature)}</TD>
                      <TD className="tabular text-right">{n(f.calls)}</TD>
                      <TD className="tabular text-right">{f.failed ? n(f.failed) : "—"}</TD>
                      <TD className="tabular text-right">{n(f.input_tokens)} / {n(f.output_tokens)}</TD>
                      <TD className="tabular text-right">{f.avg_seconds.toFixed(1)} s</TD>
                      <TD className="tabular text-right">{usd(f.cost_usd)}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            )}
            {u.ratings.length > 0 && (
              <div className="flex flex-col gap-2">
                <p className="font-medium">Ratings</p>
                <p className="text-xs text-muted-foreground">Thumbs up and down on answers, by the prompt version and model that made them: after a prompt change, compare the new version with the old.</p>
                <Table>
                  <THead><TR><TH>Feature</TH><TH>Prompt version</TH><TH>Model</TH><TH className="text-right">Useful</TH><TH className="text-right">Not useful</TH></TR></THead>
                  <TBody>
                    {u.ratings.map((r) => (
                      <TR key={`${r.feature}-${r.prompt_version}-${r.model}`}>
                        <TD>{feature(r.feature)}</TD>
                        <TD>{r.prompt_version ?? "—"}</TD>
                        <TD>{r.model ?? "—"}</TD>
                        <TD className="tabular text-right">{n(r.up)}</TD>
                        <TD className="tabular text-right">{n(r.down)}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </div>
            )}
            {u.comments.length > 0 && (
              <div className="flex flex-col gap-2">
                <p className="font-medium">Recent comments</p>
                <ul className="flex flex-col gap-2">
                  {u.comments.map((c, i) => (
                    <li key={i} className="rounded-md border p-2">
                      <p className="flex items-center gap-2 text-xs text-muted-foreground">
                        {c.rating > 0 ? <ThumbsUp className="size-3 text-success" aria-label="Useful" /> : <ThumbsDown className="size-3 text-destructive" aria-label="Not useful" />}
                        {feature(c.feature)}{c.prompt_version && <> · v{c.prompt_version}</>} · {c.by} · {formatDateTime(c.at)}
                      </p>
                      <p className="mt-1 whitespace-pre-wrap">{c.comment}</p>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {u.calls === 0 && <p className="text-muted-foreground">No calls to the AI in this period.</p>}
          </>
        )}
      </CardContent>
    </Card>
  );
}
