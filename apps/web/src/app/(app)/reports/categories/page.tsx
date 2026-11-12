import { redirect } from "next/navigation";

// Income & expenses by category now lives in Income & expenses (/reports/trends): the same ledger figures per
// account and category, month by month with totals. Old links land there.
export default function ByCategoryPage() {
  redirect("/reports/trends");
}
