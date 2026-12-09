"use client";

import { useEffect } from "react";

/** Last resort: the root layout itself crashed, so nothing of the app (its styles included) is available. Pages that
 * crash inside the ERP are caught closer, by app/(app)/error.tsx. */
export default function GlobalError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          minHeight: "100dvh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontFamily: "system-ui, sans-serif",
          textAlign: "center",
          padding: 24,
        }}
      >
        <div role="alert">
          <h1 style={{ fontSize: 20, margin: "0 0 8px" }}>Something went wrong</h1>
          <p style={{ color: "#666", margin: "0 0 16px" }}>
            Try again, or reload the page.{error.digest ? ` Code: ${error.digest}` : ""}
          </p>
          <button
            type="button"
            onClick={reset}
            style={{ padding: "8px 16px", border: "1px solid #ccc", borderRadius: 6, background: "white", cursor: "pointer" }}
          >
            Try again
          </button>
        </div>
      </body>
    </html>
  );
}
