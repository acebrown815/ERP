import { WeeklyReportView } from "@/components/weekly/weekly-report";

/** Everyone's weekly reports, counted and read by AI, for those who review everyone's (components/weekly/company-progress). */
export default function CompanyProgressPage() {
  return <WeeklyReportView view="company" />;
}
