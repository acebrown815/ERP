import type { Metadata } from "next";
import { Inter } from "next/font/google";

import { COMPANY } from "@/lib/company";
import { companyDescription, companyName } from "@/lib/company-name";

import { Providers } from "./providers";
import "./globals.css";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });

// The tab title is the display name from Settings → Company, read fresh on every request (lib/company-name.ts).
export async function generateMetadata(): Promise<Metadata> {
  const name = await companyName();
  return {
    metadataBase: new URL(COMPANY.url),
    title: { default: name, template: `%s · ${name}` },
    description: companyDescription(name),
    icons: {
      icon: [
        { url: "/icons/icon16.png", sizes: "16x16", type: "image/png" },
        { url: "/icons/icon48.png", sizes: "48x48", type: "image/png" },
        { url: "/icons/icon128.png", sizes: "128x128", type: "image/png" },
      ],
      apple: "/icons/icon128.png",
    },
  };
}

// Applies the saved theme before first paint to avoid a light/dark flash.
const themeScript = `try{var t=localStorage.getItem("theme");if(t==="dark"||(!t&&matchMedia("(prefers-color-scheme: dark)").matches))document.documentElement.classList.add("dark")}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="font-sans">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
