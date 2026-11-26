import { PageHeader } from "@/components/erp/page-header";
import { ProxiesSection } from "@/components/github/proxies-section";

/** Sourcing → Keys & Proxies → Proxies: the proxy every GitHub request goes through. */
export default function GithubProxiesPage() {
  return (
    <>
      <PageHeader title="Proxies" description="Every GitHub request of every search can go through a proxy, so GitHub sees its address instead of the server's." />
      <ProxiesSection />
    </>
  );
}
