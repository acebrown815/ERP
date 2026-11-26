import type { ReactNode } from "react";

import { MailShell } from "@/components/mail/mail-shell";

export default function MailLayout({ children }: { children: ReactNode }) {
  return <MailShell>{children}</MailShell>;
}
