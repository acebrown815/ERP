"use client";

import { AlertTriangle } from "lucide-react";
import Link from "next/link";
import { useEffect } from "react";

import { Button } from "@/components/ui/button";

/** A page of the ERP crashed while rendering. Shown in place of that page only: the sidebar, header and Ask
 * bubble stay, so the person can try again or go elsewhere without reloading. */
export default function AppError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <div role="alert" className="flex flex-col items-center justify-center gap-2 px-6 py-16 text-center">
      <AlertTriangle className="size-8 text-destructive" aria-hidden />
      <p className="font-medium">Something went wrong on this page</p>
      <p className="max-w-sm text-sm text-muted-foreground">
        Try again, or go back to the dashboard. If it keeps happening, tell an administrator what you were doing
        {error.digest ? ` and quote the code ${error.digest}` : ""}.
      </p>
      <div className="mt-2 flex gap-2">
        <Button variant="outline" size="sm" onClick={reset}>
          Try again
        </Button>
        <Button variant="ghost" size="sm" asChild>
          <Link href="/dashboard">Dashboard</Link>
        </Button>
      </div>
    </div>
  );
}
