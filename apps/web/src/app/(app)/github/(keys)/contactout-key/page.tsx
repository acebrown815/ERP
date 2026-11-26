import { PageHeader } from "@/components/erp/page-header";
import { ContactOutKeySection } from "@/components/github/contactout-key";

/** Sourcing → Keys & Proxies → ContactOut key: the company's key for ContactOut searches, and the credits left. */
export default function ContactOutKeyPage() {
  return (
    <>
      <PageHeader title="ContactOut Key" description="The company's ContactOut API key, used by everyone's ContactOut searches (Sourcing → Developers → ContactOut search), and the credits left." />
      <ContactOutKeySection />
    </>
  );
}
