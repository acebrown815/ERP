import Link from "next/link";

import { Badge } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import type { WatchHistory } from "@/lib/types";
import { formatDate } from "@/lib/utils";

const SEVERITY = { high: "destructive", medium: "warning", low: "muted" } as const;
export const STATE_LABEL: Record<string, string> = { open: "Needs attention", seen: "Seen", snoozed: "Snoozed" };

/** Everything the Watchlist found: when, until when, and what was done about it. */
export function FindingHistory({ rows, showSubject = true }: { rows: WatchHistory[]; showSubject?: boolean }) {
  return (
    <Table>
      <THead>
        <TR>
          {showSubject && <TH>About</TH>}
          <TH>Finding</TH>
          <TH>From</TH>
          <TH>Until</TH>
          <TH>State</TH>
          <TH>Note</TH>
        </TR>
      </THead>
      <TBody>
        {rows.map((r) => (
          <TR key={r.id} className={r.resolved_on ? "text-muted-foreground" : undefined}>
            {showSubject && (
              <TD className="whitespace-nowrap">
                <Link href={r.href} className="font-medium hover:underline">{r.subject}</Link>
              </TD>
            )}
            <TD>
              <span className="flex flex-wrap items-center gap-2">
                {r.title}
                <Badge variant={SEVERITY[r.severity as keyof typeof SEVERITY] ?? "muted"}>{r.severity}</Badge>
              </span>
              <span className="block text-xs text-muted-foreground">{r.detail}</span>
            </TD>
            <TD className="whitespace-nowrap">{formatDate(r.first_seen)}</TD>
            <TD className="whitespace-nowrap">{r.resolved_on ? formatDate(r.resolved_on) : <span className="font-medium text-foreground">Still there</span>}</TD>
            <TD className="whitespace-nowrap">
              {r.resolved_on ? "Gone away" : STATE_LABEL[r.status] ?? r.status}
              {r.snoozed_until && !r.resolved_on && <span className="block text-xs">until {formatDate(r.snoozed_until)}</span>}
            </TD>
            <TD className="max-w-xs text-sm">{r.note ?? ""}</TD>
          </TR>
        ))}
      </TBody>
    </Table>
  );
}
