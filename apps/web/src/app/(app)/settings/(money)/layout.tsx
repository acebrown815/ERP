"use client"; // the tabs carry their icons (components), which can't be passed from a server component

import type { ReactNode } from "react";

import { SettingsTabs } from "@/components/erp/settings-tabs";
import { MONEY_TABS } from "@/lib/nav";

/** Settings → Finance Setup: currencies and rates, payment accounts, the salary cycle and accounting periods, as
 * tabs. The URLs stay /settings/currencies, /payment-accounts, /salary-cycle and /periods ((money) is a route group). */
export default function MoneySettingsLayout({ children }: { children: ReactNode }) {
  return <SettingsTabs tabs={MONEY_TABS} label="Finance setup">{children}</SettingsTabs>;
}
