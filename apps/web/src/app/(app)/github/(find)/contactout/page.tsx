"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCheck, ChevronLeft, ChevronRight, Contact, KeyRound, Mail, Search, UserPlus, Users } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { FormField } from "@/components/erp/form-field";
import { MultiSelect } from "@/components/erp/multi-select";
import { credit, useContactOut } from "@/components/github/contactout-key";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Checkbox, Input, Select, Textarea } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import type { ContactOutCount, ContactOutPage, ContactOutPerson, ContactOutReveal } from "@/lib/types";

const EXPERIENCE_LABEL: Record<string, string> = { "0_1": "Under 1 year", "1_2": "1–2 years", "3_5": "3–5 years", "6_10": "6–10 years", "10": "Over 10 years" };
const lines = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);
const MAX_PAGES = 400; // ContactOut serves no further
const REVEAL_BATCH = 100; // the most one reveal call takes
const failed = (fallback: string) => (err: unknown) => toast.error(err instanceof ApiError ? err.message : fallback);

type Filters = {
  job_title: string[];
  skills: string[];
  location: string[];
  company: string[];
  seniority: string[];
  years_of_experience: string[];
  keyword: string;
  current_titles_only: boolean;
  company_filter: CompanyWhen;
};

type CompanyWhen = "both" | "current" | "past";
type Ticked = ContactOutPerson & { found_keyword: string; found_location: string };
type Progress = { done: number; of: number };
type RevealSum = Omit<ContactOutReveal, "saved_urls"> & { saved_urls: string[] };

/** Sourcing → Developers → ContactOut search: count (free), search (profiles without contact details), then reveal and save the emails of
 * the people chosen, into the same developer list as GitHub's. */
export default function ContactOutPage() {
  const qc = useQueryClient();
  const state = useContactOut();

  const [titles, setTitles] = useState("");
  const [skills, setSkills] = useState("");
  const [locations, setLocations] = useState("");
  const [companies, setCompanies] = useState("");
  const [keyword, setKeyword] = useState("");
  const [seniority, setSeniority] = useState<string[]>([]);
  const [experience, setExperience] = useState<string[]>([]);
  const [currentOnly, setCurrentOnly] = useState(true);
  const [companyWhen, setCompanyWhen] = useState<CompanyWhen>("both");
  const filters = (): Filters => ({
    job_title: lines(titles),
    skills: lines(skills),
    location: lines(locations),
    company: lines(companies),
    seniority,
    years_of_experience: experience,
    keyword: keyword.trim(),
    current_titles_only: currentOnly,
    company_filter: companyWhen,
  });
  const anyFilter = (() => {
    const f = filters();
    return f.keyword !== "" || [f.job_title, f.skills, f.location, f.company, f.seniority, f.years_of_experience].some((v) => v.length > 0);
  })();

  // The filters a search was made with (the results and the next pages follow them, not the form being edited).
  const [searched, setSearched] = useState<Filters | null>(null);
  const [result, setResult] = useState<ContactOutPage | null>(null);
  const [counted, setCounted] = useState<ContactOutCount | null>(null);
  // Ticked people, kept across pages, with what they were searched for (saved with them).
  const [ticked, setTicked] = useState<Map<string, Ticked>>(new Map());
  const [confirmReveal, setConfirmReveal] = useState(false);
  // The pages of the current search seen so far (going back to one, or ticking everyone, doesn't pay for it again).
  const cache = useRef<Map<number, ContactOutPerson[]>>(new Map());
  const [confirmAll, setConfirmAll] = useState(false);
  const [loadingAll, setLoadingAll] = useState<Progress | null>(null);
  const stopAll = useRef(false);
  const [revealing, setRevealing] = useState<Progress | null>(null);
  useEffect(() => () => void (stopAll.current = true), []);

  const count = useMutation({
    mutationFn: () => api.post<ContactOutCount>("/dev-search/contactout/count", filters()),
    onSuccess: setCounted,
    onError: failed("Could not count"),
  });
  const search = useMutation({
    mutationFn: ({ f, page }: { f: Filters; page: number }) => api.post<ContactOutPage>("/dev-search/contactout/search", { ...f, page }),
    onSuccess: (r, v) => {
      setResult(r);
      if (v.f !== searched) {
        setTicked(new Map());
        cache.current = new Map();
      }
      cache.current.set(r.page, r.people);
      setSearched(v.f);
      void qc.invalidateQueries({ queryKey: ["dev-search", "contactout"] }); // the credits left
    },
    onError: failed("Could not search"),
  });
  // Mark them saved here and in the pages seen, without searching again (which would spend credits).
  const markSaved = (urls: string[]) => {
    const saved = new Set(urls.map((u) => u.toLowerCase()));
    const mark = (list: ContactOutPerson[]) => list.map((p) => (saved.has(p.linkedin_url.toLowerCase()) ? { ...p, candidate_id: p.candidate_id ?? "saved" } : p));
    for (const [n, list] of cache.current) cache.current.set(n, mark(list));
    setResult((cur) => cur && { ...cur, people: mark(cur.people) });
  };
  const reported = (r: RevealSum) => {
    const parts = [
      r.no_email && `${r.no_email} had no email`,
      r.already && `${r.already} were already in the list`,
      r.same_email && `${r.same_email} had an email already in the list`,
    ].filter(Boolean);
    toast.success(`${r.saved} saved to the developer list`, {
      description: parts.length ? parts.join("; ") : undefined,
      action: r.saved ? { label: "View", onClick: () => window.location.assign("/github/developers?email_source=contactout") } : undefined,
    });
  };
  // In batches of 100: what's done stays done (and unticked) if a later batch fails, out of credits say.
  const reveal = useMutation({
    mutationFn: async () => {
      const all = [...ticked.values()];
      const sum: RevealSum = { saved: 0, saved_urls: [], no_email: 0, already: 0, same_email: 0 };
      const done: string[] = [];
      setRevealing({ done: 0, of: all.length });
      try {
        for (let i = 0; i < all.length; i += REVEAL_BATCH) {
          const batch = all.slice(i, i + REVEAL_BATCH);
          const r = await api.post<ContactOutReveal>("/dev-search/contactout/reveal", {
            profiles: batch.map((p) => ({
              linkedin_url: p.linkedin_url,
              name: p.name,
              title: p.title,
              headline: p.headline,
              company: p.company,
              location: p.location,
              found_keyword: p.found_keyword,
              found_location: p.found_location,
            })),
          });
          sum.saved += r.saved;
          sum.saved_urls.push(...r.saved_urls);
          sum.no_email += r.no_email;
          sum.already += r.already;
          sum.same_email += r.same_email;
          done.push(...batch.map((p) => p.linkedin_url));
          setRevealing({ done: done.length, of: all.length });
        }
      } finally {
        setRevealing(null);
        if (done.length) {
          markSaved(sum.saved_urls);
          setTicked((cur) => {
            const next = new Map(cur);
            for (const u of done) next.delete(u);
            return next;
          });
          if (done.length < all.length) reported(sum);
        }
        void qc.invalidateQueries({ queryKey: ["dev-search"] });
      }
      return sum;
    },
    onSuccess: reported,
    onError: failed("Could not reveal the emails"),
  });

  if (state.isError) return <ErrorState error={state.error} onRetry={() => state.refetch()} />;
  const s = state.data;
  const people = result?.people ?? [];
  const selectable = (p: ContactOutPerson) => !p.candidate_id && p.has_email;
  const pageSelectable = people.filter(selectable);
  const allTicked = pageSelectable.length > 0 && pageSelectable.every((p) => ticked.has(p.linkedin_url));
  const toggle = (list: ContactOutPerson[], on: boolean) =>
    setTicked((cur) => {
      const next = new Map(cur);
      for (const p of list) {
        if (on) next.set(p.linkedin_url, { ...p, found_keyword: searched?.job_title[0] ?? searched?.skills[0] ?? searched?.keyword ?? "", found_location: searched?.location[0] ?? "" });
        else next.delete(p.linkedin_url);
      }
      return next;
    });
  const pages = result ? Math.min(MAX_PAGES, Math.max(1, Math.ceil(result.total / result.page_size))) : 1;
  const busy = search.isPending || loadingAll !== null || revealing !== null;
  const go = (page: number) => {
    const seen = cache.current.get(page);
    if (seen && result) setResult({ ...result, page, people: seen });
    else if (searched) search.mutate({ f: searched, page });
  };
  // Ticking everyone the search found: the pages not seen yet are loaded first (search credits), one at a time.
  const missing = result ? Array.from({ length: pages }, (_, i) => i + 1).filter((n) => !cache.current.has(n)) : [];
  const missingCredits = result ? missing.reduce((sum, n) => sum + Math.max(0, Math.min(result.page_size, result.total - (n - 1) * result.page_size)), 0) : 0;
  const reachable = result ? Math.min(result.total, MAX_PAGES * result.page_size) : 0;
  const tickAll = async () => {
    if (!searched) return;
    const f = searched;
    const todo = missing;
    stopAll.current = false;
    toggle([...cache.current.values()].flat().filter(selectable), true);
    setLoadingAll({ done: 0, of: todo.length });
    try {
      for (const [i, n] of todo.entries()) {
        if (stopAll.current) break;
        const r = await api.post<ContactOutPage>("/dev-search/contactout/search", { ...f, page: n });
        cache.current.set(n, r.people);
        toggle(r.people.filter(selectable), true);
        setLoadingAll({ done: i + 1, of: todo.length });
        if (r.people.length === 0) break; // fewer than the total said
      }
    } catch (err) {
      failed("Could not load every page")(err);
    } finally {
      setLoadingAll(null);
      void qc.invalidateQueries({ queryKey: ["dev-search", "contactout"] }); // the credits left
    }
  };

  return (
    <>
      <PageHeader
        title="ContactOut"
        description="Find people by job title, skills and location, see who they are first, and pay only for the emails of the ones you choose. They're saved to the same developer list as GitHub's."
        actions={<Button variant="outline" asChild><Link href="/github/developers?email_source=contactout"><Users /> Saved from ContactOut</Link></Button>}
      />
      {!s ? (
        <TableSkeleton rows={3} />
      ) : (
        <div className="flex flex-col gap-6">
          {s.configured ? (
            <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted-foreground">
              {s.credits?.error ? (
                <span className="text-destructive">Credits unknown: {s.credits.error}</span>
              ) : (
                <>
                  <span>Search credits left: <strong className="text-foreground tabular">{credit(s.credits?.search)}</strong></span>
                  <span>Email credits left: <strong className="text-foreground tabular">{credit(s.credits?.email)}</strong></span>
                </>
              )}
              <Link className="underline" href="/github/contactout-key">The key</Link>
            </p>
          ) : (
            <EmptyState
              title="ContactOut isn't set up"
              description={s.can_manage ? "Add the company's ContactOut key under Sourcing → Keys & Proxies." : "An administrator adds the ContactOut key under Sourcing → Keys & Proxies."}
              action={<Button asChild><Link href="/github/contactout-key"><KeyRound /> ContactOut key</Link></Button>}
            />
          )}

          {s.configured && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2"><Search className="size-4" aria-hidden /> Find people</CardTitle>
                <CardDescription>
                  One value per line; several values match any of them. <strong>Count</strong> is free.{" "}
                  <strong>Search</strong> shows up to 25 people a page without contact details: 1 search credit for each person shown.
                  Emails cost 1 email credit each, only for the people you choose.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <form
                  className="flex flex-col gap-4"
                  onSubmit={(e) => {
                    e.preventDefault();
                    search.mutate({ f: filters(), page: 1 });
                  }}
                >
                  <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                    <FormField id="co_titles" label="Job titles" hint="e.g. Python Developer">
                      <Textarea id="co_titles" rows={4} value={titles} onChange={(e) => setTitles(e.target.value)} />
                    </FormField>
                    <FormField id="co_skills" label="Skills" hint="e.g. django">
                      <Textarea id="co_skills" rows={4} value={skills} onChange={(e) => setSkills(e.target.value)} />
                    </FormField>
                    <FormField id="co_locations" label="Locations" hint="e.g. Texas, United States">
                      <Textarea id="co_locations" rows={4} value={locations} onChange={(e) => setLocations(e.target.value)} />
                    </FormField>
                    <FormField id="co_companies" label="Companies" hint="Where they work or have worked">
                      <Textarea id="co_companies" rows={4} value={companies} onChange={(e) => setCompanies(e.target.value)} />
                      <Select aria-label="Current or past company" value={companyWhen} onChange={(e) => setCompanyWhen(e.target.value as CompanyWhen)}>
                        <option value="both">Current or past</option>
                        <option value="current">Current only</option>
                        <option value="past">Past only</option>
                      </Select>
                    </FormField>
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                    <FormField id="co_keyword" label="Keyword" hint='Anywhere in the profile; AND / OR and "phrases" work'>
                      <Input id="co_keyword" value={keyword} onChange={(e) => setKeyword(e.target.value)} />
                    </FormField>
                    <div className="flex flex-col gap-1.5">
                      <span className="text-sm font-medium">Seniority</span>
                      <MultiSelect placeholder="Any seniority" noun="levels" options={s.seniorities.map((v) => ({ value: v, label: v }))} value={seniority} onChange={setSeniority} />
                    </div>
                    <div className="flex flex-col gap-1.5">
                      <span className="text-sm font-medium">Years of experience</span>
                      <MultiSelect placeholder="Any experience" noun="ranges" options={s.experience.map((v) => ({ value: v, label: EXPERIENCE_LABEL[v] ?? v }))} value={experience} onChange={setExperience} />
                    </div>
                    <label className="flex items-center gap-2 self-end pb-2 text-sm">
                      <Checkbox checked={currentOnly} onChange={(e) => setCurrentOnly(e.target.checked)} /> Job title is their current one
                    </label>
                  </div>
                  <div className="flex flex-wrap items-center gap-3">
                    <Button type="button" variant="outline" disabled={!anyFilter || count.isPending} loading={count.isPending} onClick={() => count.mutate()}>Count (free)</Button>
                    <Button type="submit" disabled={!anyFilter || busy} loading={search.isPending && search.variables?.page === 1}><Search /> Search</Button>
                    {counted && (
                      <span className="text-sm text-muted-foreground">
                        About <strong className="text-foreground">{counted.total.toLocaleString()}</strong> people match; about {counted.with_email.toLocaleString()} with an email.
                      </span>
                    )}
                  </div>
                </form>
              </CardContent>
            </Card>
          )}

          {result && (
            <Card className="min-w-0">
              <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
                <div>
                  <CardTitle className="flex items-center gap-2"><Contact className="size-4" aria-hidden /> {result.total.toLocaleString()} people</CardTitle>
                  <CardDescription>Page {result.page} of {pages.toLocaleString()}. Tick the ones you want, then reveal their emails.</CardDescription>
                </div>
                <div className="flex items-center gap-2">
                  {pages > 1 && (
                    <Button variant="outline" size="sm" disabled={busy} onClick={() => (missing.length ? setConfirmAll(true) : void tickAll())} title="Tick everyone this search found who can be saved, on every page">
                      <CheckCheck /> Tick all {reachable.toLocaleString()}
                    </Button>
                  )}
                  <Button variant="outline" size="sm" disabled={result.page <= 1 || busy} onClick={() => go(result.page - 1)} title="The previous page (seen already: no credits)"><ChevronLeft /> Previous</Button>
                  <Button variant="outline" size="sm" disabled={result.page >= pages || busy} onClick={() => go(result.page + 1)} title={cache.current.has(result.page + 1) ? "The next page (seen already: no credits)" : `The next page: up to ${result.page_size} search credits`}>Next <ChevronRight /></Button>
                </div>
              </CardHeader>
              {(ticked.size > 0 || loadingAll || revealing) && (
                <div className="flex flex-wrap items-center gap-3 border-y bg-muted/40 px-4 py-2 text-sm" role="toolbar" aria-label="The people ticked">
                  <span className="font-medium tabular">{ticked.size.toLocaleString()} ticked</span>
                  {loadingAll ? (
                    <>
                      <span className="text-muted-foreground tabular" aria-live="polite">Loading page {Math.min(loadingAll.done + 1, loadingAll.of).toLocaleString()} of {loadingAll.of.toLocaleString()}…</span>
                      <Button size="sm" variant="ghost" onClick={() => (stopAll.current = true)}>Stop</Button>
                    </>
                  ) : revealing ? (
                    <span className="text-muted-foreground tabular" aria-live="polite">Revealing… {revealing.done.toLocaleString()} of {revealing.of.toLocaleString()} done</span>
                  ) : (
                    <>
                      <Button size="sm" disabled={busy} onClick={() => setConfirmReveal(true)}><Mail /> Reveal emails and save</Button>
                      <Button size="sm" variant="ghost" onClick={() => setTicked(new Map())}>Untick all</Button>
                    </>
                  )}
                </div>
              )}
              <CardContent className="p-0">
                {people.length === 0 ? (
                  <EmptyState title="Nobody matches" description="Try fewer or broader filters." />
                ) : (
                  <Table className="table-fixed">
                    <THead>
                      <TR>
                        <TH style={{ width: 44 }}>
                          <Checkbox className="block size-[18px]" aria-label="Tick everyone on this page who can be saved" checked={allTicked} disabled={pageSelectable.length === 0} onChange={(e) => toggle(pageSelectable, e.target.checked)} />
                        </TH>
                        <TH>Person</TH>
                        <TH style={{ width: 200 }}>Company</TH>
                        <TH style={{ width: 180 }}>Location</TH>
                        <TH style={{ width: 200 }}>Skills</TH>
                        <TH style={{ width: 150 }}>Email</TH>
                      </TR>
                    </THead>
                    <TBody>
                      {people.map((p) => (
                        <TR key={p.linkedin_url}>
                          <TD>
                            <Checkbox
                              className="block size-[18px]"
                              aria-label={`Tick ${p.name}`}
                              checked={ticked.has(p.linkedin_url)}
                              disabled={!selectable(p)}
                              title={p.candidate_id ? "Already in the developer list" : !p.has_email ? "ContactOut has no email for them" : undefined}
                              onChange={(e) => toggle([p], e.target.checked)}
                            />
                          </TD>
                          <TD className="overflow-hidden">
                            <a className="block truncate font-medium hover:underline" href={p.linkedin_url} target="_blank" rel="noreferrer" title={p.name}>{p.name}</a>
                            <p className="truncate text-xs text-muted-foreground" title={p.headline ?? p.title ?? ""}>{p.title ?? p.headline ?? "—"}{p.seniority && ` · ${p.seniority}`}</p>
                          </TD>
                          <TD className="overflow-hidden"><p className="truncate" title={p.company ?? ""}>{p.company ?? "—"}</p></TD>
                          <TD className="overflow-hidden"><p className="truncate" title={p.location ?? ""}>{p.location ?? "—"}</p></TD>
                          <TD className="overflow-hidden"><p className="truncate text-xs text-muted-foreground" title={p.skills.join(", ")}>{p.skills.join(", ") || "—"}</p></TD>
                          <TD>
                            {p.candidate_id ? (
                              <Badge variant="success" title="Already in the developer list"><UserPlus className="size-3" /> In the list</Badge>
                            ) : p.has_email ? (
                              <Badge variant="default" title="ContactOut has an email: revealing it costs 1 email credit">Available</Badge>
                            ) : (
                              <Badge variant="muted">No email</Badge>
                            )}
                          </TD>
                        </TR>
                      ))}
                    </TBody>
                  </Table>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      )}
      <ConfirmDialog
        open={confirmReveal}
        onOpenChange={setConfirmReveal}
        title={`Reveal ${ticked.size} email${ticked.size === 1 ? "" : "s"}?`}
        description={
          <p>
            Up to <strong>{ticked.size}</strong> email credit{ticked.size === 1 ? "" : "s"}: 1 for each email ContactOut finds.
            {s?.credits?.email !== null && s?.credits?.email !== undefined && ` ${s.credits.email.toLocaleString()} left.`} They&apos;re saved to the developer list, shared with the team.
          </p>
        }
        confirmLabel="Reveal and save"
        onConfirm={() => reveal.mutate()}
      />
      <ConfirmDialog
        open={confirmAll}
        onOpenChange={setConfirmAll}
        title={`Tick all ${reachable.toLocaleString()} people?`}
        description={
          <div className="flex flex-col gap-2">
            <p>
              The {missing.length.toLocaleString()} page{missing.length === 1 ? "" : "s"} not seen yet are loaded first: up to <strong>{missingCredits.toLocaleString()}</strong> search credit{missingCredits === 1 ? "" : "s"}
              {s?.credits?.search !== null && s?.credits?.search !== undefined && ` (${s.credits.search.toLocaleString()} left)`}. You can stop part way.
            </p>
            <p>People already in the list or without an email aren&apos;t ticked. No email credits are spent until you reveal.</p>
            {result && result.total > reachable && <p>ContactOut shows only the first {reachable.toLocaleString()} of the {result.total.toLocaleString()}: narrow the search to reach the rest.</p>}
          </div>
        }
        confirmLabel="Load and tick all"
        onConfirm={() => void tickAll()}
      />
    </>
  );
}
