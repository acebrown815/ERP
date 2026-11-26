"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { PenSquare, RefreshCw, Search, Settings, X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { createContext, type ReactNode, Suspense, useCallback, useContext, useEffect, useState } from "react";
import { toast } from "sonner";

import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Compose, type ComposeMode } from "@/components/mail/compose";
import { COMPOSE_EVENT, SEARCH, errorText, mailHref, useMailbox, useMailFolders } from "@/components/mail/folders";
import { ConnectForm, MailSettings } from "@/components/mail/settings";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useMe } from "@/lib/session";
import type { MailAccount, Mailbox, MailFolder } from "@/lib/types";

type MailContextValue = {
  mailbox: Mailbox;
  account: MailAccount;
  folders: MailFolder[];
  compose: (mode: ComposeMode) => void;
};

const MailContext = createContext<MailContextValue | null>(null);

export function useMail(): MailContextValue {
  const value = useContext(MailContext);
  if (!value) throw new Error("useMail must be used inside <MailShell>");
  return value;
}

function SearchBox() {
  const router = useRouter();
  const params = useSearchParams();
  const [value, setValue] = useState(params.get("q") ?? "");
  useEffect(() => setValue(params.get("q") ?? ""), [params]);
  return (
    <form
      role="search"
      className="relative min-w-0 flex-1 basis-64"
      onSubmit={(e) => {
        e.preventDefault();
        const q = value.trim();
        if (q) router.push(mailHref(SEARCH, { q }));
      }}
    >
      <Search className="pointer-events-none absolute left-4 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
      <input
        type="search"
        aria-label="Search mail"
        placeholder="Search mail"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        className="h-11 w-full rounded-full border border-transparent bg-muted pl-11 pr-10 text-sm outline-none transition-colors placeholder:text-muted-foreground focus:border-input focus:bg-card focus:shadow-sm"
      />
      {value && (
        <button type="button" aria-label="Clear search" className="absolute right-3 top-1/2 -translate-y-1/2 rounded-full p-1 text-muted-foreground hover:bg-background" onClick={() => setValue("")}>
          <X className="size-4" />
        </button>
      )}
    </form>
  );
}

function Connected({ mailbox, children }: { mailbox: Mailbox; children: ReactNode }) {
  const qc = useQueryClient();
  const account = mailbox.account!;
  const folders = useMailFolders(true);
  const [composing, setComposing] = useState<{ mode: ComposeMode; key: number } | null>(null);
  const [settings, setSettings] = useState(false);

  // A mailbox connected at sign-in is copied the first time Mail is opened (the worker would within 2 minutes).
  const firstCopy = account.status === "syncing" && !account.last_synced_at;
  useEffect(() => {
    if (firstCopy) api.post("/mail/sync").then(() => qc.invalidateQueries({ queryKey: ["mail"] })).catch(() => {});
  }, [firstCopy, qc]);
  // Each time the mailbox finishes updating (the first copy, the worker, Refresh), show what it brought.
  useEffect(() => {
    if (account.last_synced_at) {
      qc.invalidateQueries({ queryKey: ["mail", "folders"] });
      qc.invalidateQueries({ queryKey: ["mail", "list"] });
    }
  }, [account.last_synced_at, qc]);

  const sync = useMutation({
    mutationFn: () => api.post<MailAccount>("/mail/sync"),
    onSuccess: (a) => {
      qc.invalidateQueries({ queryKey: ["mail"] });
      if (a.status === "error") toast.error(a.last_error ?? "Sync failed");
    },
    onError: (err) => toast.error(errorText(err, "Could not refresh")),
  });

  const compose = useCallback((mode: ComposeMode) => setComposing((c) => ({ mode, key: (c?.key ?? 0) + 1 })), []);
  const closeCompose = useCallback(() => setComposing(null), []);
  // Compose in the side menu (outside this page) asks for a new email with an event, or, from another page,
  // by opening Mail with ?compose=new.
  useEffect(() => {
    const open = () => compose({ kind: "new" });
    window.addEventListener(COMPOSE_EVENT, open);
    const url = new URL(window.location.href);
    if (url.searchParams.get("compose") === "new") {
      url.searchParams.delete("compose");
      window.history.replaceState(window.history.state, "", url.pathname + url.search);
      open();
    }
    return () => window.removeEventListener(COMPOSE_EVENT, open);
  }, [compose]);

  return (
    <MailContext.Provider value={{ mailbox, account, folders: folders.data ?? [], compose }}>
      <h1 className="sr-only">Mail</h1>
      <div className="mb-4 flex items-center gap-2">
        <Suspense fallback={<div className="h-11 min-w-0 flex-1 basis-64 rounded-full bg-muted" />}><SearchBox /></Suspense>
        <div className="flex items-center gap-1">
          <Button variant="ghost" size="icon" className="rounded-full" aria-label="Refresh" title="Check for new email" loading={sync.isPending} onClick={() => sync.mutate()}>{!sync.isPending && <RefreshCw />}</Button>
          <Button variant="ghost" size="icon" className="rounded-full" aria-label="Mail settings" title="Mail settings" onClick={() => setSettings(true)}><Settings /></Button>
        </div>
      </div>
      {account.status === "error" && (
        <div role="alert" className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm">
          <span>Your mailbox couldn&apos;t be updated: {account.last_error}</span>
          <Button size="sm" variant="outline" onClick={() => setSettings(true)}>Fix it</Button>
        </div>
      )}
      {account.status === "syncing" && <p className="mb-4 text-sm text-muted-foreground">Copying your mailbox… this takes a minute the first time.</p>}
      {folders.isError ? <ErrorState error={folders.error} onRetry={() => folders.refetch()} /> : !folders.data ? <TableSkeleton rows={8} /> : children}
      {!composing && (
        <Button className="fixed bottom-6 right-6 z-40 size-14 rounded-2xl shadow-lg lg:hidden" aria-label="Compose" onClick={() => compose({ kind: "new" })}><PenSquare className="size-5" /></Button>
      )}
      {composing && <Compose key={composing.key} mode={composing.mode} account={account} onClose={closeCompose} />}
      {settings && <MailSettings mailbox={mailbox} onClose={() => setSettings(false)} />}
    </MailContext.Provider>
  );
}

/** Everything under /mail: your mailbox once it's connected (a form to connect it before that). */
export function MailShell({ children }: { children: ReactNode }) {
  const me = useMe();
  const box = useMailbox();
  if (box.isError) return <ErrorState error={box.error} onRetry={() => box.refetch()} />;
  if (!box.data) return <TableSkeleton />;
  if (!box.data.account) {
    return (
      <Card className="max-w-xl">
        <CardHeader>
          <CardTitle>Connect your mailbox</CardTitle>
          <CardDescription>
            {me.password_from_mailbox
              ? "Your mailbox connects by itself when you sign in to the ERP with your mailbox password. Sign out and in again, or connect it here."
              : "Use your @chonryong.com address and its mailbox password. Your email stays on the mail server; the ERP keeps a copy to show and search it."}
          </CardDescription>
        </CardHeader>
        <CardContent><ConnectForm mailbox={box.data} /></CardContent>
      </Card>
    );
  }
  return <Connected mailbox={box.data}>{children}</Connected>;
}
