import type { Customer } from "@/lib/customers";

/** Customer logos flowing across the page (the template's ticker style). Pauses on hover; stands still, wrapped
 * onto rows, for visitors who ask for reduced motion. Renders nothing without customers. */
export function LogoMarquee({ title, customers, preview, reverse }: { title: string; customers: Customer[]; preview?: boolean; reverse?: boolean }) {
  if (customers.length === 0) return null;
  // Enough copies to fill a wide screen, then the whole row twice so the loop is seamless.
  const row = Array.from({ length: Math.max(1, Math.ceil(8 / customers.length)) }, () => customers).flat();
  const item = (c: Customer, i: number, hidden: boolean) => (
    <li key={`${c.name}-${i}`} className="logo-item" aria-hidden={hidden || undefined}>
      {c.logo ? (
        // eslint-disable-next-line @next/next/no-img-element -- small static logos
        <img src={c.logo} alt={hidden ? "" : c.name} width={200} height={80} loading="lazy" />
      ) : (
        <span className="logo-word">{c.name}</span>
      )}
    </li>
  );
  return (
    <section className={`logos-section${preview ? " logos-preview" : ""}${reverse ? " logos-reverse" : ""}`} aria-label={title}>
      {/* The local preview rows run without a heading. */}
      {!preview && <p className="logos-title">{title}</p>}
      {/* Inside the page's content width, like every other section. */}
      <div className="shell logos-viewport">
        <ul className="logos-track">
          {row.map((c, i) => item(c, i, i >= customers.length))}
          {row.map((c, i) => item(c, i + row.length, true))}
        </ul>
      </div>
    </section>
  );
}
