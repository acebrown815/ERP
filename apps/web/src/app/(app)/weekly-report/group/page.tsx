import { WeeklyReportView } from "@/components/weekly/weekly-report";

/** Your group's progress from its weekly reports, for employees who don't review everyone's
 * (components/weekly/company-progress; those who do have the company's at /weekly-report/company). */
export default function GroupProgressPage() {
  return <WeeklyReportView view="group" />;
}
