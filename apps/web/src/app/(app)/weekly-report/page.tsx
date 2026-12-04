import { redirect } from "next/navigation";

import { WeeklyReportView } from "@/components/weekly/weekly-report";

/** Your own weekly report. The team's and the company's views used to be ?view=team and ?view=company here (links in
 * notifications sent before still are): they have their own addresses now. */
export default async function WeeklyReportPage({ searchParams }: { searchParams: Promise<{ view?: string; week?: string }> }) {
  const { view, week } = await searchParams;
  if (view === "team") redirect(`/weekly-report/team${week ? `?week=${encodeURIComponent(week)}` : ""}`);
  if (view === "company") redirect("/weekly-report/company");
  return <WeeklyReportView view="mine" />;
}
