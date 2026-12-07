"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Contact, KeyRound, Mail, Search, UserPlus, Users } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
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
  const [ticked, setTicked] = useState<Map<string, ContactOutPerson & { found_keyword: string; found_location: string }>>(new Map());
  const [confirmReveal, setConfirmReveal] = useState(false);

  const count = useMutation({
    mutationFn: () => api.post<ContactOutCount>("/dev-search/contactout/count", filters()),
    onSuccess: setCounted,
    onError: failed("Could not count"),
  });
  const search = useMutation({
    mutationFn: ({ f, page }: { f: Filters; page: number }) => api.post<ContactOutPage>("/dev-search/contactout/search", { ...f, page }),
    onSuccess: (r, v) => {
      setResult(r);
      if (v.f !== searched) setTicked(new Map());
      setSearched(v.f);
      void qc.invalidateQueries({ queryKey: ["dev-search", "contactout"] }); // the credits left
    },
    onError: failed("Could not search"),
  });
  const reveal = useMutation({
    mutationFn: () =>
      api.post<ContactOutReveal>("/dev-search/contactout/reveal", {
        profiles: [...ticked.values()].map((p) => ({
          linkedin_url: p.linkedin_url,
          name: p.name,
          title: p.title,
          headline: p.headline,
          company: p.company,
          location: p.location,
          found_keyword: p.found_keyword,
          found_location: p.found_location,
        })),
      }),
    onSuccess: (r) => {
      const parts = [
        r.no_email && `${r.no_email} had no email`,
        r.already && `${r.already} were already in the list`,
        r.same_email && `${r.same_email} had an email already in the list`,
      ].filter(Boolean);
      toast.success(`${r.saved} saved to the developer list`, {
        description: parts.length ? parts.join("; ") : undefined,
        action: r.saved ? { label: "View", onClick: () => window.location.assign("/github/developers?email_source=contactout") } : undefined,
      });
      // Mark them saved here, without searching again (which would spend credits).
      const saved = new Set(r.saved_urls.map((u) => u.toLowerCase()));
      setResult((cur) => cur && { ...cur, people: cur.people.map((p) => (saved.has(p.linkedin_url.toLowerCase()) ? { ...p, candidate_id: p.candidate_id ?? "saved" } : p)) });
      setTicked(new Map());
      void qc.invalidateQueries({ queryKey: ["dev-search"] });
    },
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
  const pages = result ? Math.max(1, Math.ceil(result.total / result.page_size)) : 1;
  const go = (page: number) => searched && search.mutate({ f: searched, page });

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
                    <Button type="submit" disabled={!anyFilter || search.isPending} loading={search.isPending && search.variables?.page === 1}><Search /> Search</Button>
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
                  <Button variant="outline" size="sm" disabled={result.page <= 1 || search.isPending} onClick={() => go(result.page - 1)} title="The previous page (uses search credits again)"><ChevronLeft /> Previous</Button>
                  <Button variant="outline" size="sm" disabled={result.page >= pages || search.isPending} onClick={() => go(result.page + 1)} title={`The next page: up to ${result.page_size} search credits`}>Next <ChevronRight /></Button>
                </div>
              </CardHeader>
              {ticked.size > 0 && (
                <div className="flex flex-wrap items-center gap-3 border-y bg-muted/40 px-4 py-2 text-sm" role="toolbar" aria-label="The people ticked">
                  <span className="font-medium tabular">{ticked.size} ticked</span>
                  <Button size="sm" disabled={reveal.isPending} onClick={() => setConfirmReveal(true)}><Mail /> Reveal emails and save</Button>
                  <Button size="sm" variant="ghost" onClick={() => setTicked(new Map())}>Untick all</Button>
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
        onConfirm={() => reveal.mutateAsync()}
      />
    </>
  );
}
