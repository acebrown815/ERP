import { redirect } from "next/navigation";

// Bid platforms now live under Bidding → Platforms. Old links land there.
export default function OldBidPlatformsPage() {
  redirect("/bidding/platforms");
}
