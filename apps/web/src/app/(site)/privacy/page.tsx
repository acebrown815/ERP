import type { Metadata } from "next";

import { type LegalSection, LegalPage } from "@/components/site/legal-page";
import { COMPANY } from "@/lib/company";
import { companyName } from "@/lib/company-name";

export const metadata: Metadata = {
  title: "Privacy policy",
  description: "What personal information we collect, why, who sees it, how long we keep it, and your choices.",
  alternates: { canonical: "/privacy" },
};

const UPDATED = "December 13, 2026";

/** Written for what this site actually does: no analytics or trackers, fonts and video served from our own server,
 * a contact form that emails the company (nothing kept on the site), and sign-in cookies for staff only. Keep it in step. */
export default async function PrivacyPage() {
  const name = await companyName();
  const legal = COMPANY.legalName || name;
  const email = COMPANY.email;
  const mail = email ? <a href={`mailto:${email}`}>{email}</a> : "the email address on our website";

  const sections: LegalSection[] = [
    {
      id: "who-we-are",
      title: "Who we are",
      body: (
        <>
          <p>
            {legal} (&ldquo;{name}&rdquo;, &ldquo;we&rdquo;, &ldquo;us&rdquo;) builds custom software, AI and data
            products, and works with individuals and partners on technology and AI training projects. We are
            responsible for the personal information described in this policy.
          </p>
          <p>
            This policy covers this website, the emails and messages you send us, and the work we do together. You can
            reach us at {mail}{COMPANY.address ? <>, or by post at {COMPANY.address}</> : null}.
          </p>
        </>
      ),
    },
    {
      id: "what-we-collect",
      title: "What we collect",
      body: (
        <>
          <p>We only collect what we need to answer you and to work together:</p>
          <ul>
            <li><strong>What you send us.</strong> Your name, email address, phone number, company, and anything you write about your project, background, experience, interests or availability.</li>
            <li><strong>Working information.</strong> If we work together: agreements, invoices, payment details needed to pay or be paid, and project files and messages.</li>
            <li><strong>Basic technical data.</strong> Like every website, our server may record your IP address, browser type and the pages requested, to keep the site secure and working.</li>
          </ul>
          <p>
            We do not ask for passwords to your accounts on other platforms, and we never need them. Please don&apos;t
            send them to us.
          </p>
        </>
      ),
    },
    {
      id: "contact-form",
      title: "Our contact form",
      body: (
        <p>
          When you press &ldquo;Send message&rdquo; on our home page, the details you entered (your name, email
          address, the service, budget and project details) are emailed to our team at {mail}, along with your
          internet (IP) address, which helps us stop spam. This website does not keep a copy. From then on, your
          message is handled like any other email you send us, and we use your email address only to reply to you.
        </p>
      ),
    },
    {
      id: "cookies",
      title: "Cookies and tracking",
      body: (
        <>
          <p>
            This website uses <strong>no analytics, advertising or tracking cookies</strong>, and no third-party
            trackers. Our fonts and videos are served from our own server, so visiting a page doesn&apos;t tell anyone
            else that you did.
          </p>
          <p>
            The only cookies are set when a member of our staff signs in to our internal system. They keep that person
            signed in and protect the session. They are strictly necessary, and visitors who don&apos;t sign in never
            receive them.
          </p>
        </>
      ),
    },
    {
      id: "how-we-use",
      title: "How we use your information",
      body: (
        <ul>
          <li>To reply to your message and discuss your project or a possible collaboration.</li>
          <li>To prepare proposals, agreements and invoices, and to deliver the work we agree on.</li>
          <li>To pay or be paid, and to keep the records the law requires.</li>
          <li>To keep this website and our systems secure.</li>
        </ul>
      ),
    },
    {
      id: "sharing",
      title: "Who we share it with",
      body: (
        <>
          <p><strong>We do not sell or rent your personal information</strong>, and we don&apos;t share it for advertising.</p>
          <p>We only share it when we need to:</p>
          <ul>
            <li>With the providers that run our email, hosting and payments, who may only use it to provide those services to us.</li>
            <li>With people working on your project with us, when that is part of the work you asked for.</li>
            <li>When the law requires it, or to protect our rights, our users or the public.</li>
            <li>If our business is reorganised or sold, with whoever continues it, under this same policy.</li>
          </ul>
        </>
      ),
    },
    {
      id: "retention",
      title: "How long we keep it",
      body: (
        <p>
          Messages that don&apos;t lead to working together are deleted within two years. Agreements, invoices and
          payment records are kept for as long as tax and accounting rules require, usually up to seven years. You can
          ask us to delete your information sooner, and we will, unless the law requires us to keep it.
        </p>
      ),
    },
    {
      id: "security",
      title: "How we protect it",
      body: (
        <p>
          This website is served over an encrypted connection (HTTPS). Access to our internal systems is limited to
          the people who need it, and each person signs in with their own account. No system is perfectly secure, so
          please don&apos;t send us anything you would not want to share by email, such as passwords or identity
          documents.
        </p>
      ),
    },
    {
      id: "your-choices",
      title: "Your choices and rights",
      body: (
        <>
          <p>You can ask us at any time to:</p>
          <ul>
            <li>tell you what personal information we hold about you, and give you a copy;</li>
            <li>correct anything that is wrong;</li>
            <li>delete your information, or stop using it for a particular purpose.</li>
          </ul>
          <p>
            Write to {mail}. We answer within 30 days, and we never charge for it or treat you differently for asking.
            Depending on where you live, for example in California or the European Union, you may have further rights
            under local law, and we will honour them.
          </p>
        </>
      ),
    },
    {
      id: "children",
      title: "Children",
      body: (
        <p>
          Our services are for adults and businesses. We do not knowingly collect information from anyone under 16.
          If you believe a child has sent us personal information, tell us and we will delete it.
        </p>
      ),
    },
    {
      id: "international",
      title: "Where your information is kept",
      body: (
        <p>
          We are based in the United States, and our systems are hosted here. If you contact us from another country,
          your information is transferred to and handled in the United States, as described in this policy.
        </p>
      ),
    },
    {
      id: "changes",
      title: "Changes to this policy",
      body: (
        <p>
          If we change how we handle personal information, we will update this page and the date at the top. For a
          significant change that affects you, we will also tell you directly if we have your contact details.
        </p>
      ),
    },
  ];

  return (
    <LegalPage
      eyebrow="LEGAL · PRIVACY"
      title="Privacy policy"
      intro={<>How {name} handles your personal information: what we collect, why, who sees it, and the choices you have. Plain language, no small print.</>}
      updated={UPDATED}
      glance={[
        { title: "No tracking", text: "No analytics, ad or tracking cookies, and no third-party trackers on this site." },
        { title: "Never sold", text: "We don't sell or rent your information, or use it for advertising." },
        { title: "You decide", text: "Ask for a copy, a correction or deletion at any time. We answer within 30 days." },
      ]}
      sections={sections}
      related={{ href: "/terms", label: "Terms of use" }}
    />
  );
}
