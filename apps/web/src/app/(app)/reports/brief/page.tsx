import { redirect } from "next/navigation";

/** The Company Brief is a view of Finance Reports → Overview; this address is kept for old links. */
export default function BriefPage() {
  redirect("/reports/overview?view=brief");
}
