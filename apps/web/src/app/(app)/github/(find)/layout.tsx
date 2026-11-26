"use client"; // the tabs carry their icons (components), which can't be passed from a server component

import type { ReactNode } from "react";

import { SettingsTabs } from "@/components/erp/settings-tabs";
import { FIND_TABS } from "@/lib/nav";

/** Sourcing → Developers: the developers found (GitHub and ContactOut, one list), and the two ways to find more, as
 * tabs. The URLs stay /github/developers, /github/searches and /github/contactout ((find) is a route group). */
export default function FindDevelopersLayout({ children }: { children: ReactNode }) {
  return <SettingsTabs tabs={FIND_TABS} label="Developers and searches">{children}</SettingsTabs>;
}
