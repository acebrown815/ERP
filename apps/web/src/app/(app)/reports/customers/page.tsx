import { redirect } from "next/navigation";

// Customer analysis now lives in Customer & supplier analysis (its Customers view). Old links land there.
export default function CustomerAnalysisPage() {
  redirect("/reports/parties");
}
