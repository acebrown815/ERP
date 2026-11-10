import {
  ArrowRight,
  BarChart3,
  Bot,
  Cloud,
  Code2,
  Database,
  Handshake,
  Layers,
  type LucideIcon,
  MessagesSquare,
  Rocket,
  Search,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Workflow,
} from "lucide-react";
import type { Metadata } from "next";
import Image from "next/image";

import { Button } from "@/components/ui/button";
import { COMPANY } from "@/lib/company";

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

type Item = { icon: LucideIcon; title: string; text: string; points: string[]; image?: string };

const SERVICES: Item[] = [
  {
    icon: Code2,
    title: "Custom software development",
    image: "/images/service-software.webp",
    text: "Software built around how your business works, not the other way round.",
    points: ["Business systems and internal tools", "APIs and integrations", "Modernising existing systems"],
  },
  {
    icon: Bot,
    title: "AI and LLM solutions",
    image: "/images/service-ai.webp",
    text: "Practical AI that saves time and answers questions from your own data.",
    points: ["AI assistants and chatbots", "Agents that automate multi-step work", "Search and answers over your documents"],
  },
  {
    icon: BarChart3,
    title: "Data science and machine learning",
    image: "/images/service-data-science.webp",
    text: "Models and analysis that turn data into decisions.",
    points: ["Forecasting and prediction", "Classification and recommendations", "Analytics and reporting"],
  },
  {
    icon: Database,
    title: "Big data and data engineering",
    image: "/images/service-data-engineering.webp",
    text: "Reliable pipelines and platforms for data at any scale.",
    points: ["Data pipelines and ETL", "Data warehouses and lakes", "Scraping, cleaning and enrichment"],
  },
  {
    icon: Cloud,
    title: "Cloud and DevOps",
    image: "/images/service-cloud.webp",
    text: "Infrastructure that is secure, monitored and easy to change.",
    points: ["Cloud setup and migration", "Automated testing and deployment", "Monitoring, backups and security"],
  },
  {
    icon: Smartphone,
    title: "Web and mobile applications",
    text: "Fast, accessible products your customers enjoy using.",
    points: ["Web applications and portals", "Mobile apps", "Dashboards and admin tools"],
  },
];

const STEPS = [
  { icon: Search, title: "Discover", text: "We learn your goals, users and constraints, and agree what success looks like." },
  { icon: Layers, title: "Plan", text: "A clear scope, timeline and price, with the riskiest questions answered first." },
  { icon: Workflow, title: "Build in short cycles", text: "Working software every one to two weeks, so you see progress and steer early." },
  { icon: Rocket, title: "Launch and support", text: "We release carefully, monitor, and keep improving once real users arrive." },
];

const MODELS = [
  { title: "Fixed-scope project", text: "A defined result for an agreed price. Best when the requirements are clear." },
  { title: "Time and materials", text: "Pay for the work done, and change direction as you learn. Best for evolving products." },
  { title: "Dedicated team", text: "Engineers who work as part of your team for as long as you need them." },
];

const TECH: { area: string; items: string[] }[] = [
  { area: "AI", items: ["Large language models", "Retrieval (RAG)", "AI agents", "PyTorch", "scikit-learn"] },
  { area: "Data", items: ["Python", "SQL", "PostgreSQL", "Data pipelines", "Analytics"] },
  { area: "Backend", items: ["Python", "FastAPI", "TypeScript", "Node.js", "REST APIs"] },
  { area: "Frontend", items: ["React", "Next.js", "TypeScript", "Tailwind CSS", "Mobile"] },
  { area: "Cloud", items: ["Docker", "AWS", "Google Cloud", "Azure", "CI/CD"] },
];

const WHY = [
  { icon: Sparkles, title: "AI-first", text: "We look for where AI genuinely helps, and build it in from the start rather than bolting it on." },
  { icon: Handshake, title: "Your requirements, not a template", text: "Every project starts from what your business needs, and is built to fit it." },
  { icon: MessagesSquare, title: "Clear communication", text: "Regular demos and plain-language updates: you always know where things stand." },
  { icon: ShieldCheck, title: "Built to last", text: "Tested, documented and secure, so the software keeps working after launch." },
];

function Section({ id, eyebrow, title, intro, children, muted }: { id: string; eyebrow: string; title: string; intro?: string; children: React.ReactNode; muted?: boolean }) {
  return (
    <section id={id} className={muted ? "scroll-mt-16 border-y bg-muted/30" : "scroll-mt-16"}>
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
        <p className="text-sm font-semibold uppercase tracking-wide text-primary">{eyebrow}</p>
        <h2 className="mt-2 max-w-3xl text-3xl font-semibold tracking-tight sm:text-4xl">{title}</h2>
        {intro && <p className="mt-4 max-w-3xl text-lg text-muted-foreground">{intro}</p>}
        <div className="mt-10">{children}</div>
      </div>
    </section>
  );
}

export default function HomePage() {
  const organization = {
    "@context": "https://schema.org",
    "@type": "Organization",
    name: COMPANY.name,
    url: COMPANY.url,
    description: COMPANY.description,
    logo: `${COMPANY.url}/icons/icon128.png`,
    ...(COMPANY.email ? { email: COMPANY.email } : {}),
    ...(COMPANY.phone ? { telephone: COMPANY.phone } : {}),
    ...(COMPANY.address ? { address: COMPANY.address } : {}),
  };
  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(organization) }} />

      <section className="relative overflow-hidden">
        <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(60%_60%_at_70%_0%,color-mix(in_oklch,var(--primary)_18%,transparent),transparent)]" />
        <div className="relative mx-auto grid max-w-6xl items-center gap-10 px-4 pb-16 pt-14 sm:px-6 sm:pb-24 sm:pt-20 lg:grid-cols-[1.15fr_1fr]">
          <div>
          <p className="inline-flex items-center gap-2 rounded-full border bg-card px-3 py-1 text-sm text-muted-foreground">
            <Sparkles className="size-4 text-primary" aria-hidden /> {COMPANY.tagline}
          </p>
          <h1 className="mt-6 max-w-4xl text-4xl font-semibold tracking-tight sm:text-5xl xl:text-6xl">
            Software, AI and data products, built to your requirements.
          </h1>
          <p className="mt-6 max-w-2xl text-lg text-muted-foreground sm:text-xl">{COMPANY.description}</p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Button size="lg" asChild>
              <a href="#contact">Start a project <ArrowRight /></a>
            </Button>
            <Button size="lg" variant="outline" asChild>
              <a href="#services">What we do</a>
            </Button>
          </div>
          </div>
          {/* White background: blended away on the light page; on a light plate in dark mode. */}
          <div className="mx-auto w-full max-w-md lg:max-w-none dark:rounded-2xl dark:bg-white dark:p-4">
            <Image src="/images/hero-art.webp" alt="" width={1000} height={816} priority unoptimized
              className="h-auto w-full mix-blend-multiply dark:mix-blend-normal" />
          </div>
        </div>
      </section>

      <Section id="services" eyebrow="Services" title="From idea to running product"
        intro="We work as an extension of your team: one partner for the software, the AI inside it, and the data it runs on.">
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {SERVICES.map((s) => (
            <article key={s.title} className="flex flex-col overflow-hidden rounded-lg border bg-card shadow-sm transition-shadow hover:shadow-md">
              {/* A light plate in both themes: the illustrations are drawn for a light background. */}
              <div className="flex h-44 items-center justify-center bg-gradient-to-br from-[#eef2fd] via-white to-[#f1ecfd]">
                {s.image ? (
                  <Image src={s.image} alt="" width={560} height={560} unoptimized loading="lazy" className="h-40 w-40 object-contain" />
                ) : (
                  <span className="flex size-20 items-center justify-center rounded-2xl bg-primary/10 text-primary"><s.icon className="size-10" aria-hidden /></span>
                )}
              </div>
              <div className="flex flex-1 flex-col p-6">
              <span className="flex items-center gap-2 text-primary"><s.icon className="size-4" aria-hidden /></span>
              <h3 className="mt-2 text-lg font-semibold">{s.title}</h3>
              <p className="mt-2 text-muted-foreground">{s.text}</p>
              <ul className="mt-4 flex flex-col gap-1.5 text-sm">
                {s.points.map((p) => (
                  <li key={p} className="flex gap-2"><span className="mt-2 size-1.5 shrink-0 rounded-full bg-primary" aria-hidden />{p}</li>
                ))}
              </ul>
              </div>
            </article>
          ))}
        </div>
      </Section>

      <Section id="approach" eyebrow="How we work" title="A clear process, and progress you can see" muted
        intro="Short cycles and regular demos keep risk low and decisions in your hands.">
        <ol className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {STEPS.map((s, i) => (
            <li key={s.title} className="rounded-lg border bg-card p-6">
              <span className="flex items-center gap-3">
                <span className="flex size-8 items-center justify-center rounded-full bg-primary text-sm font-semibold text-primary-foreground">{i + 1}</span>
                <s.icon className="size-5 text-muted-foreground" aria-hidden />
              </span>
              <h3 className="mt-4 font-semibold">{s.title}</h3>
              <p className="mt-2 text-sm text-muted-foreground">{s.text}</p>
            </li>
          ))}
        </ol>
        <h3 className="mt-14 text-xl font-semibold">Ways to work with us</h3>
        <div className="mt-5 grid gap-5 md:grid-cols-3">
          {MODELS.map((m) => (
            <div key={m.title} className="rounded-lg border bg-card p-6">
              <p className="font-semibold">{m.title}</p>
              <p className="mt-2 text-sm text-muted-foreground">{m.text}</p>
            </div>
          ))}
        </div>
      </Section>

      <Section id="technology" eyebrow="Technology" title="Modern, proven technology"
        intro="We choose tools for the problem, not for fashion, and favour ones your team can maintain.">
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-5">
          {TECH.map((t) => (
            <div key={t.area}>
              <p className="font-semibold">{t.area}</p>
              <ul className="mt-3 flex flex-wrap gap-2">
                {t.items.map((i) => <li key={i} className="rounded-full border bg-card px-3 py-1 text-sm">{i}</li>)}
              </ul>
            </div>
          ))}
        </div>
        <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {WHY.map((w) => (
            <div key={w.title} className="flex gap-3">
              <w.icon className="mt-0.5 size-5 shrink-0 text-primary" aria-hidden />
              <div>
                <p className="font-semibold">{w.title}</p>
                <p className="mt-1 text-sm text-muted-foreground">{w.text}</p>
              </div>
            </div>
          ))}
        </div>
      </Section>

      <section id="contact" className="scroll-mt-16 border-t bg-primary text-primary-foreground">
        <div className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-16 sm:px-6 md:flex-row md:items-center md:justify-between">
          <div>
            <h2 className="text-3xl font-semibold tracking-tight">Tell us what you need to build</h2>
            <p className="mt-3 max-w-2xl opacity-90">
              Describe your idea or problem. We will come back with questions, a suggested approach, and an estimate.
            </p>
            {COMPANY.location && <p className="mt-2 opacity-90">{COMPANY.location}</p>}
          </div>
          {COMPANY.email && (
            <div className="flex flex-col gap-2 md:items-end">
              <Button size="lg" variant="outline" className="border-primary-foreground/40 bg-primary-foreground text-primary hover:bg-primary-foreground/90" asChild>
                <a href={`mailto:${COMPANY.email}?subject=${encodeURIComponent("New project")}`}>Email {COMPANY.email} <ArrowRight /></a>
              </Button>
              {COMPANY.phone && <a href={`tel:${COMPANY.phone.replace(/[^\d+]/g, "")}`} className="text-sm opacity-90 hover:opacity-100">{COMPANY.phone}</a>}
            </div>
          )}
        </div>
      </section>
    </>
  );
}
