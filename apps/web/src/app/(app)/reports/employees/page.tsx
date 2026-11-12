import { redirect } from "next/navigation";

// The employee salary report was merged into Employee Performance (paid and balance owed columns, and a
// "Salary by period" download). Old links and bookmarks land there.
export default function EmployeeSalaryReportPage() {
  redirect("/reports/employee-performance");
}
