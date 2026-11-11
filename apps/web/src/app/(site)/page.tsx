import type { Metadata } from "next";
import type { ReactNode } from "react";

import { ContactForm } from "@/components/site/contact-form";
import { LogoMarquee } from "@/components/site/logo-marquee";
import { COMPANY } from "@/lib/company";
import { CUSTOMERS, CUSTOMERS_TITLE } from "@/lib/customers";
import { previewRows } from "@/lib/customers-preview";
import { LOGO } from "@/lib/site";

export const metadata: Metadata = {
  title: { absolute: `${COMPANY.name}: ${COMPANY.tagline}` },
  description: COMPANY.description,
  alternates: { canonical: "/" },
  openGraph: {
    title: `${COMPANY.name}: ${COMPANY.tagline}`,
    description: COMPANY.description,
    url: "/",
    siteName: COMPANY.name,
    type: "website",
    images: [{ url: "/images/share.jpg", width: 1200, height: 630, alt: `${COMPANY.name}: ${COMPANY.tagline}` }],
  },
  twitter: { card: "summary_large_image", title: `${COMPANY.name}: ${COMPANY.tagline}`, description: COMPANY.description, images: ["/images/share.jpg"] },
};

// ---- the illustrations on the service cards (pure CSS/SVG, from the template; two drawn for our data services) ----

const AiArt = () => (
  <div className="service-art ai-art" aria-hidden="true">
    <div className="ai-node center-node">AI</div>
    <div className="ai-node node-1">DATA</div>
    <div className="ai-node node-2">TOOLS</div>
    <div className="ai-node node-3">RAG</div>
    <div className="ai-node node-4">API</div>
    <svg viewBox="0 0 400 220" preserveAspectRatio="none"><path d="M200 110L85 50M200 110L310 48M200 110L95 180M200 110L310 178" /></svg>
  </div>
);

const CodeArt = () => (
  <div className="service-art code-art" aria-hidden="true">
    <div className="code-window">
      <div className="window-dots">● ● ●</div>
      <div><b>const</b> system = <em>await</em> build({"{"}</div>
      <div>&nbsp;&nbsp;fitsYourBusiness: <span>true</span>,</div>
      <div>&nbsp;&nbsp;scale: <span>&quot;as you grow&quot;</span></div>
      <div>{"});"}</div>
      <div className="code-cursor" />
    </div>
  </div>
);

const DataArt = () => (
  <div className="service-art data-art" aria-hidden="true">
    <div className="chart-card">
      <small>DEMAND FORECAST</small>
      <span className="forecast">↗ +18%</span>
      <div className="chart-bars"><i /><i /><i /><i /><i /><i /><i /></div>
      <svg viewBox="0 0 300 90" preserveAspectRatio="none"><path d="M0 70 C40 60 60 66 90 50 S150 40 180 30 S250 12 300 6" /></svg>
    </div>
  </div>
);

const PipelineArt = () => (
  <div className="service-art pipeline-art" aria-hidden="true">
    <div className="pipe-node">SOURCES<small>apps · files · web</small></div>
    <span className="pipe-arrow">→</span>
    <div className="pipe-node hub">PIPELINE<small>clean · enrich</small></div>
    <span className="pipe-arrow">→</span>
    <div className="pipe-node">WAREHOUSE<small>ready to query</small></div>
  </div>
);

const CloudArt = () => (
  <div className="service-art cloud-art" aria-hidden="true">
    <div className="cloud-layer layer-1">CLOUD</div>
    <div className="cloud-layer layer-2">DEPLOY</div>
    <div className="cloud-layer layer-3">MONITOR</div>
  </div>
);

const AppsArt = () => (
  <div className="service-art design-art" aria-hidden="true">
    <div className="design-panel panel-back" />
    <div className="design-panel panel-front"><span /><span /><span /></div>
    <div className="design-pointer">↗</div>
  </div>
);

type Service = { label: string; title: string; text: string; tags: string[]; art: () => ReactNode; featured?: boolean };

const SERVICES: Service[] = [
  {
    label: "01 — INTELLIGENCE",
    title: "AI and LLM solutions",
    text: "Practical AI that saves time and answers questions from your own data: assistants, agents that automate multi-step work, and search over your documents.",
    tags: ["AI assistants", "Agents", "RAG"],
    art: AiArt,
    featured: true,
  },
  {
    label: "02 — ENGINEERING",
    title: "Custom software development",
    text: "Software built around how your business works, not the other way round: business systems, internal tools, APIs and integrations.",
    tags: ["Business systems", "APIs", "Modernisation"],
    art: CodeArt,
  },
  {
    label: "03 — INSIGHT",
    title: "Data science and machine learning",
    text: "Models and analysis that turn data into decisions: forecasting, classification, recommendations and reporting.",
    tags: ["Forecasting", "Machine learning", "Analytics"],
    art: DataArt,
  },
  {
    label: "04 — DATA",
    title: "Big data and data engineering",
    text: "Reliable pipelines and platforms for data at any scale, from collection and cleaning to warehouses ready to query.",
    tags: ["Pipelines & ETL", "Warehouses", "Scraping"],
    art: PipelineArt,
  },
  {
    label: "05 — INFRASTRUCTURE",
    title: "Cloud and DevOps",
    text: "Infrastructure that is secure, monitored and easy to change: cloud setup and migration, automated testing and deployment.",
    tags: ["AWS / GCP / Azure", "CI/CD", "Security"],
    art: CloudArt,
  },
  {
    label: "06 — EXPERIENCE",
    title: "Web and mobile applications",
    text: "Fast, accessible products your customers enjoy using: web apps and portals, mobile apps, dashboards and admin tools.",
    tags: ["Web apps", "Mobile", "Dashboards"],
    art: AppsArt,
  },
];

const STEPS = [
  { symbol: "◎", title: "Discover", text: "We learn your goals, users and constraints, and agree what success looks like." },
  { symbol: "◇", title: "Plan", text: "A clear scope, timeline and price, with the riskiest questions answered first." },
  { symbol: "⌘", title: "Build in short cycles", text: "Working software every one to two weeks, so you see progress and steer early." },
  { symbol: "↗", title: "Launch and support", text: "We release carefully, monitor, and keep improving once real users arrive." },
];

const MODELS = [
  { title: "Fixed-scope project", text: "A defined result for an agreed price. Best when the requirements are clear." },
  { title: "Time and materials", text: "Pay for the work done, and change direction as you learn. Best for evolving products." },
  { title: "Dedicated team", text: "Engineers who work as part of your team for as long as you need them." },
];

const WHY = [
  { title: "AI-first", text: "We look for where AI genuinely helps, and build it in from the start rather than bolting it on." },
  { title: "Your requirements, not a template", text: "Every project starts from what your business needs, and is built to fit it." },
  { title: "Clear communication", text: "Regular demos and plain-language updates: you always know where things stand." },
  { title: "Built to last", text: "Tested, documented and secure, so the software keeps working after launch." },
];

const TECH = [
  { area: "AI", items: ["LLMs", "RAG", "AI agents", "PyTorch"] },
  { area: "DATA", items: ["Python", "SQL", "PostgreSQL", "Pipelines"] },
  { area: "BACKEND", items: ["FastAPI", "Node.js", "TypeScript", "REST APIs"] },
  { area: "FRONTEND", items: ["React", "Next.js", "Tailwind CSS", "Mobile"] },
  { area: "CLOUD", items: ["Docker", "AWS", "Google Cloud", "CI/CD"] },
];

const FAQ = [
  {
    q: "What kinds of projects do you take on?",
    a: "Custom software, AI assistants and automation, data science, data engineering, cloud work, and web and mobile apps. We can start from an idea or join a product that already exists.",
  },
  {
    q: "Can you improve a system we already have?",
    a: "Yes. We look at its architecture, performance, security and usability, then suggest improvements in steps, so the system keeps working while it gets better.",
  },
  {
    q: "How does a project start?",
    a: "With a conversation about your goals, constraints and timeline. We come back with questions, a suggested approach and an estimate, often starting with a short discovery phase.",
  },
  {
    q: "How do you price the work?",
    a: "As a fixed-scope project when the requirements are clear, as time and materials when they are still evolving, or as a dedicated team working alongside yours.",
  },
  {
    q: "Do you support software after launch?",
    a: "Yes. We can keep monitoring, maintaining and improving it, and add features as your needs change.",
  },
];

function SectionTop({ kicker, title, intro }: { kicker: string; title: ReactNode; intro?: string }) {
  return (
    <div className="section-top reveal">
      <div>
        <div className="kicker">{kicker}</div>
        <h2>{title}</h2>
      </div>
      {intro && <p>{intro}</p>}
    </div>
  );
}

export default function HomePage() {
  const organization = {
    "@context": "https://schema.org",
    "@type": "Organization",
    name: COMPANY.name,
    url: COMPANY.url,
    description: COMPANY.description,
    logo: `${COMPANY.url}${LOGO}`,
    ...(COMPANY.email ? { email: COMPANY.email } : {}),
    ...(COMPANY.phone ? { telephone: COMPANY.phone } : {}),
    ...(COMPANY.address ? { address: COMPANY.address } : {}),
  };
  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(organization) }} />

      <section className="hero shell">
        <div className="hero-backdrop" aria-hidden="true" />
        <div className="hero-copy">
          <div className="eyebrow"><span className="pulse" /> {COMPANY.tagline.toUpperCase()} <span className="eyebrow-line" /> BUILT TO YOUR REQUIREMENTS</div>
          <h1>Software &amp; AI<br /><em>built around</em> <span className="outline-word">your business.</span></h1>
          <p className="hero-lede">{COMPANY.description}</p>
          <div className="hero-actions">
            <a className="button button-primary" href="#contact">Start a project <span aria-hidden="true">↗</span></a>
            <a className="text-link" href="#services">Explore what we do <span aria-hidden="true">↘</span></a>
          </div>
          <div className="hero-proof">
            <div className="avatar-stack" aria-hidden="true"><span>AI</span><span>DATA</span><span>DEV</span></div>
            <p><strong>Discover → build → support</strong><br />One partner, end to end.</p>
          </div>
        </div>
        <div className="hero-visual" aria-hidden="true">
          <div className="orbit orbit-1" />
          <div className="orbit orbit-2" />
          <div className="orbit orbit-3" />
          <div className="core">
            {/* eslint-disable-next-line @next/next/no-img-element -- the logo, decorative here */}
            <div className="core-inner"><img src={LOGO} alt="" width={100} height={100} /></div>
          </div>
          <div className="float-card float-top"><span className="status-dot" /> AI ASSISTANTS <strong>Grounded in your data</strong></div>
          <div className="float-card float-left">
            <span className="float-icon">⌘</span>
            <div><small>AUTOMATION</small><strong>Agent workflows <span className="live">LIVE</span></strong></div>
          </div>
          <div className="float-card float-bottom">
            <div className="bars"><i /><i /><i /><i /><i /><i /><i /><i /><i /></div>
            <div><small>DELIVERY</small><strong>Demos every 1–2 weeks</strong></div>
          </div>
          <span className="star star-a">✦</span>
          <span className="star star-b">✳</span>
        </div>
        <div className="hero-bottom"><span>SCROLL TO EXPLORE <b>↓</b></span><span>01 / INTRODUCTION</span></div>
      </section>

      <LogoMarquee title={CUSTOMERS_TITLE} customers={CUSTOMERS} />
      {/* Development server only: logos in the git-ignored preview folder (lib/customers-preview.ts). */}
      {previewRows().map((r, i) => (
        <LogoMarquee key={r.title} title={r.title} customers={r.customers} preview reverse={i % 2 === 1} />
      ))}

      <section className="section shell" id="services">
        <SectionTop
          kicker="01 / WHAT WE DO"
          title={<>From idea to<br /><span className="gradient-text">running product.</span></>}
          intro="We work as an extension of your team: one partner for the software, the AI inside it, and the data it runs on."
        />
        <div className="service-grid">
          {SERVICES.map((s) => (
            <article key={s.title} className={`service-card reveal${s.featured ? " featured" : ""}`}>
              <div className="service-top"><span>{s.label}</span><span className="card-arrow" aria-hidden="true">↗</span></div>
              <s.art />
              <h3>{s.title}</h3>
              <p>{s.text}</p>
              <div className="tag-row">{s.tags.map((t) => <span key={t}>{t}</span>)}</div>
            </article>
          ))}
        </div>
      </section>

      <section className="section work-section" id="work">
        <div className="shell">
          <SectionTop
            kicker="02 / WHAT WE BUILD"
            title={<>Ideas made <span className="gradient-text">real.</span></>}
            intro="Examples of the kinds of products we build. These are illustrations, not client results."
          />
          <div className="work-grid">
            <article className="work-card work-card-large reveal">
              <div className="work-art work-art-one" aria-hidden="true">
                <div className="mock-browser">
                  <div className="mock-top"><span>● ● ●</span><span>ops / overview</span><span>◉</span></div>
                  <div className="mock-body">
                    <aside><span className="mock-logo">✳</span><i /><i /><i /><i /></aside>
                    <div className="mock-content">
                      <small>OPERATIONS OVERVIEW</small>
                      <h4>Intelligence at work.</h4>
                      <div className="mock-metrics">
                        <div><small>WORKFLOWS</small><b>128</b></div>
                        <div><small>SUCCESS RATE</small><b>99.2%</b></div>
                        <div><small>ACTIVE AGENTS</small><b>24</b></div>
                      </div>
                      <div className="mock-chart">
                        <svg viewBox="0 0 500 130" preserveAspectRatio="none">
                          <defs>
                            <linearGradient id="chartfill" x1="0" y1="0" x2="0" y2="1"><stop stopColor="#7b8cff" stopOpacity=".4" /><stop offset="1" stopColor="#7b8cff" stopOpacity="0" /></linearGradient>
                          </defs>
                          <path d="M0 110 L45 95 L90 102 L140 60 L180 75 L230 35 L280 50 L330 20 L380 40 L430 8 L500 15 L500 130 L0 130Z" fill="url(#chartfill)" />
                          <path d="M0 110 L45 95 L90 102 L140 60 L180 75 L230 35 L280 50 L330 20 L380 40 L430 8 L500 15" stroke="#a5b2ff" strokeWidth="3" fill="none" />
                        </svg>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
              <div className="work-info">
                <div>
                  <span className="work-label">EXAMPLE / AI AUTOMATION</span>
                  <h3>Operations platforms</h3>
                  <p>Dashboards that run and watch automated workflows and AI agents, so a team sees what is happening at a glance.</p>
                </div>
              </div>
            </article>
            <article className="work-card reveal">
              <div className="work-art work-art-two" aria-hidden="true">
                <div className="phone-frame">
                  <div className="phone-pill" />
                  <small>FINANCIAL OVERVIEW</small>
                  <h4>Good morning, Alex.</h4>
                  <div className="balance-card"><small>TOTAL BALANCE</small><strong>$48,920.50</strong><div className="mini-bars"><i /><i /><i /><i /><i /><i /><i /></div></div>
                  <div className="phone-row"><span>↗ &nbsp; Revenue</span><b>+$12,400</b></div>
                  <div className="phone-row"><span>↘ &nbsp; Expenses</span><b>−$3,280</b></div>
                </div>
              </div>
              <div className="work-info">
                <div>
                  <span className="work-label">EXAMPLE / BUSINESS APPS</span>
                  <h3>Financial and business apps</h3>
                  <p>Web and mobile apps that make money, stock and operations easy to follow.</p>
                </div>
              </div>
            </article>
            <article className="work-card reveal">
              <div className="work-art work-art-three" aria-hidden="true">
                <div className="chat-window">
                  <div className="chat-head"><span className="chat-icon">✦</span><div><strong>Knowledge AI</strong><small>Grounded in your documents</small></div><span className="online" /></div>
                  <div className="chat-bubble question">Summarize the latest project updates.</div>
                  <div className="chat-bubble answer"><span>✦</span><p>Here are the key updates from your workspace, with linked sources and next steps.</p></div>
                  <div className="chat-input">Ask anything about your knowledge… <b>↑</b></div>
                </div>
              </div>
              <div className="work-info">
                <div>
                  <span className="work-label">EXAMPLE / GENERATIVE AI</span>
                  <h3>Knowledge assistants</h3>
                  <p>Secure AI assistants that answer from your own documents and data, with sources.</p>
                </div>
              </div>
            </article>
          </div>
        </div>
      </section>

      <section className="section shell" id="process">
        <SectionTop
          kicker="03 / HOW WE WORK"
          title={<>A clear process,<br />and <span className="gradient-text">progress you can see.</span></>}
          intro="Short cycles and regular demos keep risk low and decisions in your hands."
        />
        <div className="process-grid">
          {STEPS.map((s, i) => (
            <article key={s.title} className="process-step reveal">
              <span className="step-number">{String(i + 1).padStart(2, "0")}</span>
              <div className="step-symbol" aria-hidden="true">{s.symbol}</div>
              <h3>{s.title}</h3>
              <p>{s.text}</p>
            </article>
          ))}
        </div>
        <p className="models-title reveal">WAYS TO WORK WITH US</p>
        <div className="models">
          {MODELS.map((m) => (
            <div key={m.title} className="model reveal">
              <h3>{m.title}</h3>
              <p>{m.text}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="about-section section" id="about">
        <div className="shell about-grid">
          <div className="about-visual reveal" aria-hidden="true">
            <div className="about-ring ring-one" />
            <div className="about-ring ring-two" />
            <div className="about-center">BUILD<br /><span>BEYOND</span><span className="about-star">✳</span></div>
            {COMPANY.location && <span className="about-coordinate">{COMPANY.location.toUpperCase()}</span>}
          </div>
          <div className="about-copy reveal">
            <div className="kicker">04 / WHY {COMPANY.name.toUpperCase()}</div>
            <h2>Small enough to care.<br /><span className="gradient-text">Built to deliver.</span></h2>
            <p>We believe the best technology feels effortless. Behind that simplicity is careful engineering, close collaboration, and a focus on solving the right problem for each customer.</p>
            <div className="about-values">
              {WHY.map((w, i) => (
                <div key={w.title}>
                  <span>{String(i + 1).padStart(2, "0")}</span>
                  <div><h3>{w.title}</h3><p>{w.text}</p></div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      <section className="section shell tech-section" id="technology">
        <SectionTop
          kicker="05 / OUR TOOLKIT"
          title={<>Technology is the tool.<br /><span className="gradient-text">Impact is the goal.</span></>}
          intro="We choose proven tools for the problem, not for fashion, and favour ones your team can maintain."
        />
        <div className="tech-grid reveal">
          {TECH.map((t) => (
            <div key={t.area}>
              <small>{t.area}</small>
              {t.items.map((i) => <strong key={i}>{i}</strong>)}
            </div>
          ))}
        </div>
      </section>

      <section className="faq-section section shell" id="faq">
        <SectionTop kicker="06 / FAQ" title={<>Good questions.<br /><span className="gradient-text">Straight answers.</span></>} />
        <div className="faq-list">
          {FAQ.map((f) => (
            <details key={f.q} className="reveal">
              <summary>{f.q}<span aria-hidden="true">+</span></summary>
              <p>{f.a}</p>
            </details>
          ))}
        </div>
      </section>

      <section className="contact-section" id="contact">
        <div className="shell contact-grid">
          <div className="contact-copy reveal">
            <div className="kicker">07 / START SOMETHING</div>
            <h2>Have a big idea?<br /><span className="gradient-text">Let&apos;s build it.</span></h2>
            <p>Describe your idea or problem. We&apos;ll come back with questions, a suggested approach, and an estimate.</p>
            {COMPANY.email && <a className="email-link" href={`mailto:${COMPANY.email}`}>{COMPANY.email} <span aria-hidden="true">↗</span></a>}
            <ul className="contact-details">
              {COMPANY.phone && <li><span>PHONE</span><a href={`tel:${COMPANY.phone.replace(/[^\d+]/g, "")}`}>{COMPANY.phone}</a></li>}
              {COMPANY.address && <li><span>OFFICE</span>{COMPANY.address}</li>}
            </ul>
            <div className="contact-note"><span className="pulse" /> OPEN TO NEW PROJECTS</div>
          </div>
          {COMPANY.email && <ContactForm email={COMPANY.email} />}
        </div>
      </section>
    </>
  );
}
