"use client"; // the tabs carry their icons (components), which can't be passed from a server component

import type { ReactNode } from "react";

import { SettingsTabs } from "@/components/erp/settings-tabs";
import { KEY_TABS } from "@/lib/nav";

/** Sourcing → Keys & Proxies: the GitHub tokens, the ContactOut key and the proxies, as tabs. The URLs stay
 * /github/tokens, /github/contactout-key and /github/proxies ((keys) is a route group). */
export default function KeysLayout({ children }: { children: ReactNode }) {
  return <SettingsTabs tabs={KEY_TABS} label="Keys and proxies">{children}</SettingsTabs>;
}
