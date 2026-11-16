import { Badge } from "@/components/ui/misc";
import { formatAmount } from "@/lib/money";

/** Where a bid stands, in the order it moves (apps/api/app/modules/platform_bids/models.py: STATUSES). */
export const STATUS = {
  submitted: { label: "Submitted", variant: "muted" },
  viewed: { label: "Viewed", variant: "outline" },
  replied: { label: "Replied", variant: "default" },
  interview: { label: "Interview", variant: "default" },
  offer: { label: "Offer", variant: "warning" },
  hired: { label: "Hired", variant: "success" },
  declined: { label: "Declined", variant: "destructive" },
  withdrawn: { label: "Withdrawn", variant: "muted" },
  no_response: { label: "No response", variant: "muted" },
} as const;
export type Status = keyof typeof STATUS;

export const KIND = { proposal: "Proposal", application: "Application", assessment: "Assessment" } as const;
export type Kind = keyof typeof KIND;

export const RATE = { fixed: "Fixed", hourly: "Hourly", none: "None" } as const;
export type Rate = keyof typeof RATE;

export const PLATFORM_KIND = { freelance: "Freelance", ai_training: "AI training", job_board: "Job board", other: "Other" } as const;
export type PlatformKind = keyof typeof PLATFORM_KIND;

export function StatusBadge({ status }: { status: string }) {
  const s = STATUS[status as Status] ?? { label: status, variant: "muted" as const };
  return <Badge variant={s.variant} className="whitespace-nowrap">{s.label}</Badge>;
}

export function pct(v: string | null | undefined): string {
  return v === null || v === undefined ? "—" : `${Math.round(Number(v) * 1000) / 10}%`;
}

/** "800 USD", "25 USD/hr"; nothing for no amount. */
export function money(amount: string | null | undefined, currency: string, rate?: string): string {
  if (amount === null || amount === undefined) return "—";
  return `${formatAmount(amount)} ${currency}${rate === "hourly" ? "/hr" : ""}`;
}

/** Hired bids' value, by currency: "1,200 USD · 300 EUR". */
export function won(byCurrency: Record<string, string>): string {
  const parts = Object.entries(byCurrency).filter(([, v]) => Number(v) > 0);
  return parts.length ? parts.map(([c, v]) => `${formatAmount(v)} ${c}`).join(" · ") : "—";
}

/** The CSV / Google Sheet template: the API's header row, the form's fields in order, and one example row. */
export function templateCsv(columns: string[]): string {
  const example: Record<string, string> = {
    // Date, Title and Link are all a row needs; the rest is optional.
    Date: new Date().toISOString().slice(0, 10),
    Title: "React dashboard for a logistics startup",
    Link: "https://www.upwork.com/jobs/~0123456789",
    Platform: "Upwork",
    Status: "Submitted",
    Client: "",
    Profile: "",
    Type: "",
    "Rate type": "",
    Amount: "",
    Currency: "",
    Credits: "",
    Notes: "",
    Person: "",
  };
  const cell = (v: string) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
  return [columns.map(cell).join(","), columns.map((c) => cell(example[c] ?? "")).join(",")].join("\n") + "\n";
}

export function download(name: string, content: string, type = "text/csv;charset=utf-8") {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
