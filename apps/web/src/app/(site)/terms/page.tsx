import type { Metadata } from "next";
import Link from "next/link";

import { type LegalSection, LegalPage } from "@/components/site/legal-page";
import { COMPANY } from "@/lib/company";
import { companyName } from "@/lib/company-name";

export const metadata: Metadata = {
  title: "Terms of use",
  description: "The rules for using this website, and what it does and doesn't promise.",
  alternates: { canonical: "/terms" },
};

const UPDATED = "November 12, 2026";

export default async function TermsPage() {
  const name = await companyName();
  const legal = COMPANY.legalName || name;
  const mail = COMPANY.email ? <a href={`mailto:${COMPANY.email}`}>{COMPANY.email}</a> : "the email address on our website";

  const sections: LegalSection[] = [
    {
      id: "agreement",
      title: "About these terms",
      body: (
        <>
          <p>
            These terms apply to your use of this website, run by {legal} (&ldquo;{name}&rdquo;, &ldquo;we&rdquo;,
            &ldquo;us&rdquo;). By using the site you agree to them. If you don&apos;t agree, please don&apos;t use it.
          </p>
          <p>
            How we handle personal information is explained in our <Link href="/privacy">privacy policy</Link>, which is
            part of these terms.
          </p>
        </>
      ),
    },
    {
      id: "information-only",
      title: "Information, not an offer",
      body: (
        <>
          <p>
            Everything on this site, including our services, examples and answers to frequent questions, is general
            information. It is not an offer, a quote, a contract or professional advice.
          </p>
          <p>
            Any work we do together, and any collaboration or income-sharing arrangement, is agreed in a separate written
            agreement before it starts. If that agreement and this website ever say different things, the agreement
            wins.
          </p>
        </>
      ),
    },
    {
      id: "opportunities",
      title: "AI training and other opportunities",
      body: (
        <>
          <p>When we talk about AI training work, freelance platforms or other opportunities:</p>
          <ul>
            <li><strong>No guarantee of income.</strong> Earnings depend on your qualifications, assessment results, project availability, client decisions and the work delivered. Any amounts mentioned are examples, not promises.</li>
            <li><strong>Platforms decide.</strong> Eligibility, pay rates and access are set by each platform, not by us, and can change at any time.</li>
            <li><strong>Your accounts stay yours.</strong> You own and control your accounts on other platforms. Registration, identity verification, assessments, interviews and anything else that requires you personally must be done by you. We will never do them for you.</li>
            <li><strong>Platform rules come first.</strong> You are responsible for following each platform&apos;s terms, and we only take part in work where those terms allow it.</li>
          </ul>
        </>
      ),
    },
    {
      id: "platforms",
      title: "Other companies and platforms",
      body: (
        <>
          <p>
            Names, logos and trademarks of other companies and platforms shown on this site belong to their owners.
            Showing them does not mean those companies sponsor or endorse us, unless we say so.
          </p>
          <p>
            Links to other websites are provided for convenience. We don&apos;t control those sites and aren&apos;t
            responsible for their content, terms or privacy practices.
          </p>
        </>
      ),
    },
    {
      id: "acceptable-use",
      title: "Using this site",
      body: (
        <>
          <p>Please use this site lawfully and fairly. In particular, don&apos;t:</p>
          <ul>
            <li>try to get into our internal systems, staff accounts or anyone else&apos;s information without permission;</li>
            <li>disrupt or overload the site, or probe it for weaknesses without our written permission;</li>
            <li>copy the site&apos;s content in bulk, or use automated tools to collect it;</li>
            <li>send us anything unlawful, harmful, or that you have no right to share.</li>
          </ul>
          <p>
            The sign-in area is for our staff and people we have invited only. Found a security problem? Please tell us
            at {mail}. We appreciate it.
          </p>
        </>
      ),
    },
    {
      id: "content",
      title: "Our content",
      body: (
        <p>
          The text, design, images, video and code of this site belong to {name} or are used with permission. You may
          view and share pages for your own, non-commercial use. Anything else, such as republishing our content,
          needs our written permission first.
        </p>
      ),
    },
    {
      id: "what-you-send",
      title: "What you send us",
      body: (
        <p>
          Ideas and project details you send us stay yours. We use them only to reply and to discuss working together,
          as described in our <Link href="/privacy">privacy policy</Link>. Please don&apos;t send confidential
          information until we have agreed in writing to keep it confidential.
        </p>
      ),
    },
    {
      id: "disclaimer",
      title: "No warranties",
      body: (
        <p>
          We work to keep this site accurate and available, but it is provided &ldquo;as is&rdquo; and &ldquo;as
          available&rdquo;. To the extent the law allows, we make no warranties about it, express or implied, including
          that it is error-free, uninterrupted, or fit for a particular purpose.
        </p>
      ),
    },
    {
      id: "liability",
      title: "Limits on our liability",
      body: (
        <p>
          To the extent the law allows, we are not liable for indirect, incidental or consequential losses, or for lost
          profits, income or data, arising from your use of this site or from relying on its content. Nothing in these
          terms limits liability that cannot be limited by law.
        </p>
      ),
    },
    {
      id: "law",
      title: "Governing law",
      body: (
        <p>
          These terms are governed by the laws of the State of Florida, United States, without regard to its conflict of
          laws rules. Any dispute about them or this website will be heard in the state or federal courts serving
          Marion County, Florida, unless the law where you live says otherwise. Before going to court, we ask that you
          contact us so we can try to resolve it together.
        </p>
      ),
    },
    {
      id: "changes",
      title: "Changes to these terms",
      body: (
        <p>
          We may update these terms. The date at the top shows the latest version, and using the site after a change
          means you accept the updated terms. If any part of these terms turns out to be unenforceable, the rest still
          applies.
        </p>
      ),
    },
  ];

  return (
    <LegalPage
      eyebrow="LEGAL · TERMS"
      title="Terms of use"
      intro={<>The rules for using the {name} website, and what it does and doesn&apos;t promise. Written to be read, not skimmed past.</>}
      updated={UPDATED}
      glance={[
        { title: "Information, not offers", text: "Any actual work will begin only after we both agree to and sign a separate written agreement, which will define the official terms of our collaboration." },
        { title: "Realistic about income", text: "Your earnings depend on your performance and results, and we're here to help you build a steady, sustainable income." },
        { title: "Your accounts are yours", text: "You always maintain full ownership and control of your accounts and handle anything that requires your personal involvement." },
      ]}
      sections={sections}
      related={{ href: "/privacy", label: "Privacy policy" }}
    />
  );
}
