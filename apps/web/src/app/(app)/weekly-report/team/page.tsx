import { WeeklyReportView } from "@/components/weekly/weekly-report";

/** The team's weekly reports, for one week (?week=, a Monday; this week without it). */
export default function TeamReportsPage() {
  return <WeeklyReportView view="team" />;
}
