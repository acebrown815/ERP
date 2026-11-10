"use client";

import { ImageOff } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";

/**
 * An email's content. HTML is already cleaned by the API (mail/parse.py); it is shown in a sandboxed frame that
 * can't run scripts or touch the ERP, with its own policy that blocks remote images (they can track that you
 * opened the email) until the reader chooses to show them. Links open in a new tab.
 */
export function MessageBody({ html, text }: { html: string; text: string }) {
  const [images, setImages] = useState(false);
  if (!html) {
    return <pre className="whitespace-pre-wrap break-words font-sans text-sm leading-relaxed">{text || "(no content)"}</pre>;
  }
  const remote = /<img[^>]+src="https?:/i.test(html) || /url\(\s*['"]?https?:/i.test(html);
  const policy = [
    "default-src 'none'",
    "style-src 'unsafe-inline'",
    `img-src data:${images ? " https:" : ""}`,
    "font-src data:",
  ].join("; ");
  const doc = `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="${policy}">
<base target="_blank">
<style>body{margin:16px;font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;color:#111;background:#fff;overflow-wrap:anywhere}img{max-width:100%;height:auto}table{max-width:100%}</style>
</head><body>${html}</body></html>`;
  return (
    <div className="flex flex-col gap-2">
      {remote && !images && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-muted/40 px-3 py-2 text-sm">
          <span className="flex items-center gap-2 text-muted-foreground"><ImageOff className="size-4" aria-hidden /> Images from the internet are hidden to protect your privacy.</span>
          <Button size="sm" variant="outline" onClick={() => setImages(true)}>Show images</Button>
        </div>
      )}
      <iframe
        key={images ? "images" : "plain"}
        title="Email content"
        sandbox="allow-popups allow-popups-to-escape-sandbox"
        referrerPolicy="no-referrer"
        srcDoc={doc}
        className="h-[60vh] min-h-80 w-full rounded-md border bg-white"
      />
    </div>
  );
}
