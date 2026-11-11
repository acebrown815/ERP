"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

/** "Staff sign in" for visitors, "Open dashboard" for staff already signed in (the readable CSRF cookie says so). */
export function AccountLink({ className }: { className?: string }) {
  const [signedIn, setSignedIn] = useState(false);
  useEffect(() => setSignedIn(document.cookie.split("; ").some((c) => c.startsWith("erp_csrf="))), []);
  return (
    <Link className={className} href={signedIn ? "/dashboard" : "/login"}>
      {signedIn ? "Open dashboard" : "Staff sign in"}
    </Link>
  );
}
