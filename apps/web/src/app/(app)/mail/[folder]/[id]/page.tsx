"use client";

import { useParams } from "next/navigation";

import { MailThread } from "@/components/mail/mail-thread";

export default function MailMessagePage() {
  const { folder, id } = useParams<{ folder: string; id: string }>();
  return <MailThread key={id} slug={decodeURIComponent(folder)} id={id} />;
}
