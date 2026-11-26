"use client";

import { useParams } from "next/navigation";

import { MailList } from "@/components/mail/mail-list";

export default function MailFolderPage() {
  const { folder } = useParams<{ folder: string }>();
  return <MailList slug={decodeURIComponent(folder)} />;
}
