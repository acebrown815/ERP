"use client"; // the tabs carry their icons (components), which can't be passed from a server component

import type { ReactNode } from "react";

import { SettingsTabs } from "@/components/erp/settings-tabs";
import { BID_TABS } from "@/lib/nav";

/** Bidding → BidBot & Settings: the BidBot extension to download, the bidding sheets (connections, tabs and their
 * platforms, profile names) and the list of platforms, as tabs. The URLs stay /bidding/extension, /bidding/sheets and
 * /bidding/platforms ((setup) is a route group). */
export default function BidSettingsLayout({ children }: { children: ReactNode }) {
  return <SettingsTabs tabs={BID_TABS} label="BidBot and settings">{children}</SettingsTabs>;
}
