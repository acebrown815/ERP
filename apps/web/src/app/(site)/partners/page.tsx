import type { Metadata } from "next";
import Link from "next/link";

import { PartnersHeroArt } from "@/components/site/hero-art";
import { COMPANY } from "@/lib/company";
import { companyName } from "@/lib/company-name";

export const metadata: Metadata = {
  title: "AI & technology opportunities",
  description:
    "How AI training platforms work, what they pay, which ones to explore, and how we build real projects together with partners.",
  alternates: { canonical: "/partners" },
};

const FIELDS = ["Finance", "Accounting", "Mathematics", "Business", "Writing", "Research", "Software development", "Science", "Law", "Healthcare"];

const STEPS = [
  { title: "Register", text: "Create a professional profile that highlights your experience, education and skills." },
  { title: "Qualify", text: "Complete the platform's assessments, interviews or technical evaluations yourself." },
  { title: "Get matched", text: "Receive invitations to projects that fit your qualifications." },
  { title: "Do the work", text: "Evaluate AI responses, review information, solve problems, write, or share specialist expertise." },
  { title: "Get paid", text: "Paid by the platform, hourly or per task, according to each project's terms." },
];

const RATES = [
  { kind: "General AI evaluation", rate: "$15–30" },
  { kind: "Writing and research", rate: "$20–40" },
  { kind: "Software development", rate: "$30–80" },
  { kind: "Specialized technical work", rate: "$50–150+" },
];

const PLATFORMS = [
  "Handshake AI",
  "DataAnnotation",
  "Provn",
  "SME Careers",
  "Snorkel AI Experts",
  "Workada",
  "Alignerr",
  "Mindrift",
  "Meridial Marketplace",
  "Braintrust",
  "AfterQuery Experts",
  "Outlier AI",
];

const PROJECTS = [
  "AI development and integration",
  "Websites and web applications",
  "Software engineering",
  "Business process automation",
  "APIs and system integration",
  "Technical consulting and IT services",
];

const TOGETHER = [
  { title: "Find the right projects", text: "Identify clients and projects that fit our combined skills, on Upwork or directly." },
  { title: "Win them properly", text: "Write clear proposals and project plans that represent each person's role accurately." },
  { title: "Build and deliver", text: "Plan and implement together, with milestones, documentation and regular check-ins." },
  { title: "Share fairly", text: "Agree in writing, before starting, how each project's payment is shared, based on each person's work." },
];

/** For individuals and professionals: an honest guide to AI training platforms, and partnership on real client
 * projects. Written in the company's voice ("we"). Everyone uses their own accounts; we never work on anyone else's
 * platform account. */
export default async function PartnersPage() {
  const name = await companyName();
  return (
    <div className="pt">
      <header className="pt-hero">
        <div className="shell pt-hero-grid">
          <div>
            <p className="legal-eyebrow"><span className="pulse" /> OPPORTUNITIES · PARTNERS</p>
            <h1>AI & technology opportunities.<br /><span className="gradient-text">Let&apos;s build them together.</span></h1>
            <p className="pt-lede">
              AI tools like ChatGPT, Claude and Gemini rely on real people to train, evaluate, test and improve them.
              You don&apos;t need to be an AI engineer to take part. And for professionals who want more, we partner on
              real software and AI projects for clients.
            </p>
            <div className="pt-hero-actions">
              <Link className="button button-primary" href="/#contact">Start a conversation <span aria-hidden="true">↗</span></Link>
              <a className="text-link" href="#how-it-works">How it works <span aria-hidden="true">↓</span></a>
            </div>
          </div>
          <div className="pt-hero-side">
            <div className="pt-hero-art">
              <PartnersHeroArt />
            </div>
            <div className="pt-fields" aria-label="Fields that can qualify">
              <p>Professionals who may qualify</p>
              <ul>{FIELDS.map((f) => <li key={f}>{f}</li>)}</ul>
            </div>
          </div>
        </div>
      </header>

      <section className="pt-section shell" id="how-it-works">
        <div className="pt-head">
          <span className="pt-kicker">01</span>
          <h2>How AI training platforms work</h2>
          <p>The process is straightforward, and you do every step yourself, on your own account.</p>
        </div>
        <ol className="pt-steps">
          {STEPS.map((s, i) => (
            <li key={s.title}>
              <span className="pt-step-num">{i + 1}</span>
              <h3>{s.title}</h3>
              <p>{s.text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="pt-section shell">
        <div className="pt-earn">
          <div className="pt-head">
            <span className="pt-kicker">02</span>
            <h2>What can it pay?</h2>
            <p>Pay depends on your expertise, location, the type of project and your availability. These are illustrative ranges that platforms advertise.</p>
          </div>
          <div className="pt-rates">
            <table>
              <thead><tr><th>Project type</th><th>Example rate</th></tr></thead>
              <tbody>
                {RATES.map((r) => (
                  <tr key={r.kind}><td>{r.kind}</td><td><strong>{r.rate}</strong> / hour</td></tr>
                ))}
              </tbody>
            </table>
            <p className="pt-example">
              For example, a project paying <strong>$50/hour</strong> for <strong>20 hours a week</strong> comes to
              $1,000 a week before taxes.
            </p>
            <p className="pt-warning">
              <strong>These are examples, not promises.</strong> Earnings are never guaranteed. Rates, hours and
              project availability vary, are set by each platform, and can change or stop at any time.
            </p>
          </div>
        </div>
      </section>

      <section className="pt-section shell">
        <div className="pt-head">
          <span className="pt-kicker">03</span>
          <h2>Platforms worth exploring</h2>
          <p>Each has its own registration, qualification, project availability and payment rules. Explore several rather than depending on one.</p>
        </div>
        <ul className="pt-platforms">
          {PLATFORMS.map((p) => <li key={p}>{p}</li>)}
        </ul>
        <p className="pt-note">
          We are not affiliated with these platforms; their names belong to their owners. Your account is yours: you
          register, verify your identity, take the assessments and do the work yourself, under each platform&apos;s
          rules.
        </p>
      </section>

      <section className="pt-section pt-band" id="work-together">
        <div className="shell">
          <div className="pt-head">
            <span className="pt-kicker">04</span>
            <h2>Partner with us on real projects</h2>
            <p>
              Beyond the platforms, we build software and AI for international clients, on Upwork and directly. If you
              bring expertise, client relationships or a network, we bring 12+ years of full-stack, AI and software
              engineering.
            </p>
          </div>
          <div className="pt-partner-grid">
            <div className="pt-card">
              <h3>Projects we take on</h3>
              <ul className="pt-checks">{PROJECTS.map((p) => <li key={p}>{p}</li>)}</ul>
            </div>
            <div className="pt-card">
              <h3>How we work together</h3>
              <ol className="pt-mini-steps">
                {TOGETHER.map((t) => (
                  <li key={t.title}><strong>{t.title}.</strong> {t.text}</li>
                ))}
              </ol>
            </div>
          </div>
          <p className="pt-note pt-note-light">
            Each person uses their own Upwork account and represents their role accurately. We only collaborate in ways
            Upwork and the client allow.
          </p>
        </div>
      </section>

      <section className="pt-section shell">
        <div className="pt-about">
          <div className="pt-avatar" aria-hidden="true">12+<small>years</small></div>
          <div>
            <span className="pt-kicker">05</span>
            <h2>About {name}</h2>
            <p>
              {name} is an AI-first software company, led by a team of senior AI and full-stack engineers with more
              than 12 years of professional experience in software development and technology.
            </p>
            <p>
              Since 2020 we have delivered for US-based companies, an experience that showed us how much international
              collaboration can offer. Today we build long-term partnerships with professionals and businesses across
              the United States and Europe.
            </p>
            <p>
              We look for partners with an entrepreneurial mindset, and we combine our technical depth with their
              expertise to create work that is valuable for everyone involved: our clients, our partners and us.
            </p>
            <ul className="pt-values">
              <li>Written agreements</li>
              <li>Clear, fair shares</li>
              <li>Your accounts stay yours</li>
              <li>Long-term partnerships</li>
            </ul>
          </div>
        </div>
      </section>

      <section className="pt-section shell">
        <div className="pt-cta">
          <div>
            <span className="pt-kicker pt-kicker-light">06</span>
            <h2>Let&apos;s start small and grow together</h2>
            <p>
              No big commitment up front. We start with one or two suitable projects, agree a practical working
              arrangement in writing, look at the results, and grow from there. Earnings are never guaranteed: they
              depend on qualifications, client requirements and successful delivery. What we can promise is
              transparency and a real long-term partnership.
            </p>
          </div>
          <div className="pt-cta-actions">
            <Link className="button button-primary" href="/#contact">Tell us about yourself <span aria-hidden="true">↗</span></Link>
            {COMPANY.email && <a href={`mailto:${COMPANY.email}`}>{COMPANY.email}</a>}
            <Link href="/faq">Read the FAQ <span aria-hidden="true">→</span></Link>
          </div>
        </div>
      </section>
    </div>
  );
}
