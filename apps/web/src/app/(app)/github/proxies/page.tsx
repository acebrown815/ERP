import { redirect } from "next/navigation";

/** Proxies moved onto the Tokens page (GitHub → Tokens & Proxies). */
export default function GithubProxiesPage() {
  redirect("/github/tokens#proxies");
}
