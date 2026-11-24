import { redirect } from "next/navigation";

// The bidding sheets now live under Bidding → Bidding Sheets. Old links land there.
export default function OldBiddingSheetsPage() {
  redirect("/bidding/sheets");
}
