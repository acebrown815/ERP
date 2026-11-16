"use client"; // the tabs carry their icons (components), which can't be passed from a server component

import type { ReactNode } from "react";

import { SettingsTabs } from "@/components/erp/settings-tabs";
import { BID_TABS } from "@/lib/nav";

/** Settings → Bids: the bidding sheets (connections, tabs and their platforms, profile names) and the list of
 * platforms, as tabs. The URLs stay /settings/bidding and /settings/bid-platforms ((bids) is a route group). */
export default function BidSettingsLayout({ children }: { children: ReactNode }) {
  return <SettingsTabs tabs={BID_TABS} label="Bid settings">{children}</SettingsTabs>;
}
