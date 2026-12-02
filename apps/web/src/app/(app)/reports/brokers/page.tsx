import { redirect } from "next/navigation";

// The brokers report now lives in Customer & supplier analysis (its Brokers view). Old links land there.
export default function BrokersPage() {
  redirect("/reports/parties?view=brokers");
}
