"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { TableSkeleton } from "@/components/erp/states";

/** /mail opens the Inbox (shown only once the mailbox is connected: before that, Mail shows how to connect it). */
export default function MailPage() {
  const router = useRouter();
  useEffect(() => router.replace("/mail/inbox"), [router]);
  return <TableSkeleton rows={8} />;
}
