"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

/** "Sign in" for visitors, "Open dashboard" for staff already signed in (the readable CSRF cookie says so). */
export function AccountLink() {
  const [signedIn, setSignedIn] = useState(false);
  useEffect(() => setSignedIn(document.cookie.split("; ").some((c) => c.startsWith("erp_csrf="))), []);
  return (
    <Button variant="outline" size="sm" asChild>
      <Link href={signedIn ? "/dashboard" : "/login"}>{signedIn ? "Open dashboard" : "Staff sign in"}</Link>
    </Button>
  );
}
