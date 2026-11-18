"use client"; // the tabs carry their icons (components), which can't be passed from a server component

import type { ReactNode } from "react";

import { SettingsTabs } from "@/components/erp/settings-tabs";
import { DATA_TABS } from "@/lib/nav";

/** Settings → Data & Backups: importing existing data, and backups, as tabs. The URLs stay /settings/imports and
 * /settings/backups ((data) is a route group). */
export default function DataSettingsLayout({ children }: { children: ReactNode }) {
  return <SettingsTabs tabs={DATA_TABS} label="Data settings">{children}</SettingsTabs>;
}
