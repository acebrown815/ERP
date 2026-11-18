import type { ReactNode } from "react";

/** Original illustrations for /services, drawn in the site's palette (violet → teal). No product logos: those belong
 * to their owners. Each is a 400 × 300 scene on a soft card. Backgrounds, cards, placeholder bars and labels take
 * classes (sa-*) coloured by the theme in site.css, so the scenes are light in light mode and dark in dark mode;
 * brand-coloured shapes and the white marks on them stay the same in both. */
const V1 = "#7c6bff";
const V2 = "#5545ce";
const T1 = "#087e96";
const T2 = "#7de5e2";

function Frame({ id, children }: { id: string; children: ReactNode }) {
  return (
    <svg viewBox="0 0 400 300" role="img" aria-hidden="true" className="svc-art-svg">
      <defs>
        <linearGradient id={`${id}-bg`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" className="sa-bg1" />
          <stop offset="1" className="sa-bg2" />
        </linearGradient>
        <linearGradient id={`${id}-v`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor={V1} />
          <stop offset="1" stopColor={V2} />
        </linearGradient>
        <linearGradient id={`${id}-t`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor={T2} />
          <stop offset="1" stopColor={T1} />
        </linearGradient>
        <pattern id={`${id}-dots`} width="16" height="16" patternUnits="userSpaceOnUse">
          <circle cx="2" cy="2" r="1.2" fill={V2} opacity=".12" />
        </pattern>
        <filter id={`${id}-sh`} x="-20%" y="-20%" width="140%" height="160%">
          <feDropShadow dx="0" dy="8" stdDeviation="10" floodColor={V2} floodOpacity=".16" />
        </filter>
      </defs>
      <rect width="400" height="300" rx="24" fill={`url(#${id}-bg)`} />
      <rect width="400" height="300" rx="24" fill={`url(#${id}-dots)`} />
      <circle cx="350" cy="40" r="70" fill={V1} opacity=".07" />
      <circle cx="40" cy="270" r="60" fill={T1} opacity=".07" />
      {children}
    </svg>
  );
}

const card = (id: string) => ({ className: "sa-card", filter: `url(#${id}-sh)` });

const ART: Record<string, (id: string) => ReactNode> = {
  "ai-automation": (id) => (
    <>
      <path d="M118 150 H160 M240 150 H282" stroke={V1} strokeWidth="3" strokeDasharray="6 6" />
      <rect x="40" y="100" width="78" height="100" rx="12" {...card(id)} />
      {[124, 140, 156, 172].map((y, i) => <rect key={y} x="56" y={y} width={i === 3 ? 30 : 46} height="6" rx="3" fill={i === 0 ? V1 : undefined} className={i === 0 ? undefined : "sa-bar"} />)}
      <polygon points="200,98 245,124 245,176 200,202 155,176 155,124" fill={`url(#${id}-v)`} filter={`url(#${id}-sh)`} />
      <text x="200" y="158" textAnchor="middle" fontFamily="Space Grotesk, sans-serif" fontWeight="700" fontSize="24" fill="#fff">AI</text>
      <circle cx="200" cy="150" r="66" fill="none" stroke={V1} strokeOpacity=".25" strokeDasharray="3 7" />
      <rect x="282" y="108" width="80" height="84" rx="12" {...card(id)} />
      <circle cx="322" cy="140" r="16" fill={`url(#${id}-t)`} />
      <path d="M314 140 l6 6 l11 -12" stroke="#fff" strokeWidth="3.5" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      <rect x="298" y="166" width="48" height="6" rx="3" className="sa-bar-t" />
      <g fill={V1}><circle cx="139" cy="150" r="4" /><circle cx="261" cy="150" r="4" /></g>
    </>
  ),
  "ai-training": (id) => (
    <>
      <rect x="70" y="52" width="260" height="150" rx="14" {...card(id)} />
      <rect x="70" y="52" width="260" height="30" rx="14" fill={`url(#${id}-v)`} />
      <rect x="70" y="68" width="260" height="14" fill={`url(#${id}-v)`} />
      <g fill="#fff" opacity=".8"><circle cx="88" cy="67" r="4" /><circle cx="102" cy="67" r="4" /><circle cx="116" cy="67" r="4" /></g>
      <rect x="92" y="100" width="120" height="10" rx="5" className="sa-bar" />
      <rect x="92" y="120" width="90" height="10" rx="5" className="sa-bar" />
      <rect x="92" y="148" width="104" height="34" rx="10" className="sa-panel" stroke={V1} strokeOpacity=".4" />
      <text x="144" y="170" textAnchor="middle" fontFamily="DM Sans, sans-serif" fontSize="12" fontWeight="700" className="sa-label-v">Prompt ✦</text>
      <g transform="translate(238 104)">
        <rect width="70" height="78" rx="10" className="sa-panel-t" />
        {[18, 34, 26, 50].map((h, i) => <rect key={i} x={10 + i * 14} y={64 - h} width="9" height={h} rx="3" fill={i === 3 ? T1 : T2} />)}
      </g>
      {[130, 200, 270].map((x, i) => (
        <g key={x} transform={`translate(${x} 236)`}>
          <circle r="14" cy="-6" fill={i === 1 ? `url(#${id}-v)` : `url(#${id}-t)`} />
          <path d="M-22 26 a22 18 0 0 1 44 0" fill={i === 1 ? V2 : T1} opacity=".85" />
        </g>
      ))}
    </>
  ),
  databricks: (id) => (
    <>
      {[0, 1, 2].map((i) => (
        <g key={i} transform={`translate(200 ${200 - i * 44})`}>
          <polygon points="0,-34 120,0 0,34 -120,0" fill={i === 2 ? `url(#${id}-v)` : i === 1 ? `url(#${id}-t)` : undefined} className={i === 0 ? "sa-card" : undefined} filter={`url(#${id}-sh)`} opacity={i === 0 ? 1 : 0.95} />
          {i === 0 && <polygon points="0,-34 120,0 0,34 -120,0" fill="none" stroke={V1} strokeOpacity=".3" />}
        </g>
      ))}
      <text x="200" y="117" textAnchor="middle" fontFamily="Space Grotesk, sans-serif" fontWeight="700" fontSize="13" fill="#fff" letterSpacing="2">AI · BI</text>
      <text x="200" y="161" textAnchor="middle" fontFamily="Space Grotesk, sans-serif" fontWeight="700" fontSize="13" fill="#fff" letterSpacing="2">DELTA</text>
      <text x="200" y="205" textAnchor="middle" fontFamily="Space Grotesk, sans-serif" fontWeight="700" fontSize="13" className="sa-label-v" letterSpacing="2">RAW DATA</text>
      {[60, 100, 300, 340].map((x, i) => <circle key={x} cx={x} cy={i % 2 ? 248 : 70} r="6" fill={i < 2 ? T1 : V1} opacity=".6" />)}
      <path d="M66 76 Q110 110 140 140 M334 76 Q300 100 270 118" stroke={V1} strokeOpacity=".35" strokeWidth="2" fill="none" strokeDasharray="4 5" />
    </>
  ),
  sap: (id) => (
    <>
      <circle cx="200" cy="150" r="44" fill={`url(#${id}-v)`} filter={`url(#${id}-sh)`} />
      <text x="200" y="146" textAnchor="middle" fontFamily="Space Grotesk, sans-serif" fontWeight="700" fontSize="13" fill="#fff">ERP</text>
      <text x="200" y="164" textAnchor="middle" fontFamily="DM Sans, sans-serif" fontSize="10" fill="#fff" opacity=".85">one truth</text>
      {[
        [80, 70, "Finance"],
        [320, 70, "Sales"],
        [80, 230, "Supply"],
        [320, 230, "People"],
      ].map(([x, y, label], i) => (
        <g key={String(label)}>
          <path d={`M${x} ${y} L200 150`} stroke={i % 2 ? T1 : V1} strokeOpacity=".4" strokeWidth="2.5" strokeDasharray="5 6" />
          <rect x={Number(x) - 48} y={Number(y) - 24} width="96" height="48" rx="12" {...card(id)} />
          <circle cx={Number(x) - 28} cy={Number(y)} r="8" fill={i % 2 ? T2 : undefined} className={i % 2 ? undefined : "sa-bar"} />
          <text x={Number(x) - 14} y={Number(y) + 4} fontFamily="DM Sans, sans-serif" fontSize="12" fontWeight="700" className="sa-ink">{label}</text>
        </g>
      ))}
    </>
  ),
  "ai-ml": (id) => {
    const layers = [[70, [90, 150, 210]], [160, [70, 120, 180, 230]], [250, [90, 150, 210]], [335, [150]]] as const;
    return (
      <>
        {layers.slice(0, -1).map(([x, ys], li) =>
          ys.map((y) =>
            layers[li + 1]![1].map((y2) => <line key={`${x}-${y}-${y2}`} x1={x} y1={y} x2={layers[li + 1]![0]} y2={y2} stroke={V1} strokeOpacity=".18" strokeWidth="1.5" />),
          ),
        )}
        {layers.map(([x, ys], li) =>
          ys.map((y) => (
            <circle key={`${x}-${y}`} cx={x} cy={y} r={li === 3 ? 22 : 13} fill={li === 3 ? `url(#${id}-v)` : li % 2 ? `url(#${id}-t)` : undefined} className={li === 0 || li === 2 ? "sa-card" : undefined} stroke={li === 0 || li === 2 ? V1 : "none"} strokeWidth="2.5" filter={`url(#${id}-sh)`} />
          )),
        )}
        <text x="335" y="155" textAnchor="middle" fontFamily="Space Grotesk, sans-serif" fontWeight="700" fontSize="13" fill="#fff">94%</text>
        <rect x="270" y="236" width="104" height="30" rx="15" className="sa-card" filter={`url(#${id}-sh)`} />
        <text x="322" y="256" textAnchor="middle" fontFamily="DM Sans, sans-serif" fontSize="11" fontWeight="700" className="sa-label-t">↗ forecast</text>
      </>
    );
  },
  "cyber-security": (id) => (
    <>
      <circle cx="200" cy="150" r="104" fill="none" stroke={V1} strokeOpacity=".15" />
      <circle cx="200" cy="150" r="78" fill="none" stroke={T1} strokeOpacity=".2" strokeDasharray="4 8" />
      <path d="M200 66 L262 90 V148 C262 190 236 220 200 236 C164 220 138 190 138 148 V90 Z" fill={`url(#${id}-v)`} filter={`url(#${id}-sh)`} />
      <rect x="178" y="146" width="44" height="36" rx="8" fill="#fff" />
      <path d="M186 146 V134 a14 14 0 0 1 28 0 V146" stroke="#fff" strokeWidth="6" fill="none" />
      <circle cx="200" cy="162" r="5" fill={V2} />
      <rect x="198" y="164" width="4" height="10" rx="2" fill={V2} />
      {([[70, 90], [330, 110], [86, 220], [318, 222]] as const).map(([x, y], i) => (
        <g key={i}>
          <rect x={x - 26} y={y - 14} width="52" height="28" rx="8" {...card(id)} />
          <circle cx={x - 12} cy={y} r="5" fill={i === 1 ? "#e0a43b" : T1} />
          <rect x={x - 2} y={y - 3} width="18" height="6" rx="3" className="sa-bar" />
        </g>
      ))}
    </>
  ),
  "cloud-services": (id) => (
    <>
      <path d="M118 150 a42 42 0 0 1 58 -54 a56 56 0 0 1 104 22 a38 38 0 0 1 4 76 H126 a38 38 0 0 1 -8 -44 Z" className="sa-card" filter={`url(#${id}-sh)`} />
      <path d="M150 168 l16 -16 l14 12 l26 -30 l20 18 l26 -22" stroke={`url(#${id}-t)`} strokeWidth="4" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="252" cy="130" r="6" fill={T1} />
      {[90, 170, 250].map((x, i) => (
        <g key={x} transform={`translate(${x} 222)`}>
          <rect width="62" height="48" rx="10" fill={i === 1 ? `url(#${id}-v)` : `url(#${id}-t)`} filter={`url(#${id}-sh)`} />
          {[12, 24, 36].map((y) => <rect key={y} x="10" y={y - 4} width="28" height="4" rx="2" fill="#fff" opacity=".85" />)}
          <circle cx="48" cy="12" r="3" fill="#fff" />
        </g>
      ))}
      {[121, 201, 281].map((x) => <path key={x} d={`M${x} 214 V196`} stroke={V1} strokeWidth="2.5" strokeDasharray="3 4" />)}
    </>
  ),
  "microsoft-technologies": (id) => (
    <>
      <rect x="60" y="56" width="280" height="188" rx="16" {...card(id)} />
      <rect x="60" y="56" width="280" height="30" rx="16" className="sa-panel" />
      <rect x="60" y="72" width="280" height="14" className="sa-panel" />
      <g fill={V1} opacity=".5"><circle cx="78" cy="71" r="4" /><circle cx="92" cy="71" r="4" /><circle cx="106" cy="71" r="4" /></g>
      <g transform="translate(80 104)">
        {[0, 1, 2, 3].map((i) => <rect key={i} x={(i % 2) * 40} y={Math.floor(i / 2) * 40} width="34" height="34" rx="8" fill={i === 0 || i === 3 ? `url(#${id}-v)` : `url(#${id}-t)`} opacity={i === 3 ? 0.6 : 1} />)}
      </g>
      <g transform="translate(176 104)">
        <rect width="144" height="114" rx="10" className="sa-panel" />
        <path d="M14 90 L44 64 L70 74 L100 40 L130 50" stroke={V2} strokeWidth="3.5" fill="none" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M14 90 L44 64 L70 74 L100 40 L130 50 V100 H14 Z" fill={V1} opacity=".12" />
        <circle cx="100" cy="40" r="5" fill={T1} />
      </g>
      <rect x="80" y="196" width="74" height="8" rx="4" className="sa-bar" />
      <rect x="80" y="212" width="50" height="8" rx="4" className="sa-bar" />
    </>
  ),
  servicenow: (id) => (
    <>
      <path d="M40 150 H360" stroke={V1} strokeOpacity=".25" strokeWidth="3" strokeDasharray="2 8" strokeLinecap="round" />
      {[
        [36, "New", "var(--sa-bar)", 0],
        [128, "Approve", T2, 1],
        [220, "In progress", "#cfc7ff", 2],
      ].map(([x, label, color, i]) => (
        <g key={String(label)} transform={`translate(${x} ${Number(i) % 2 ? 160 : 92})`}>
          <rect width="96" height="56" rx="12" {...card(id)} />
          <rect x="12" y="12" width="40" height="8" rx="4" style={{ fill: String(color) }} />
          <text x="12" y="40" fontFamily="DM Sans, sans-serif" fontSize="12" fontWeight="700" className="sa-ink">{label}</text>
        </g>
      ))}
      <circle cx="352" cy="150" r="28" fill={`url(#${id}-t)`} filter={`url(#${id}-sh)`} />
      <path d="M340 150 l8 8 l15 -17" stroke="#fff" strokeWidth="5" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      <text x="352" y="208" textAnchor="middle" fontFamily="DM Sans, sans-serif" fontSize="12" fontWeight="700" className="sa-label-t">Done</text>
      <g fill={V1}>{[132, 224].map((x) => <circle key={x} cx={x} cy="150" r="5" />)}</g>
    </>
  ),
  "model-n": (id) => (
    <>
      <rect x="56" y="70" width="140" height="170" rx="14" {...card(id)} />
      <rect x="76" y="94" width="70" height="9" rx="4" fill={V1} />
      {[118, 134, 150, 166].map((y, i) => <rect key={y} x="76" y={y} width={i === 3 ? 60 : 100} height="7" rx="3.5" className="sa-bar" />)}
      <path d="M78 206 c10 -14 22 6 32 -6 s18 4 26 -2" stroke={V2} strokeWidth="2.5" fill="none" strokeLinecap="round" />
      <g transform="translate(214 70)">
        <rect width="130" height="100" rx="14" {...card(id)} />
        {[30, 46, 38, 64].map((h, i) => <rect key={i} x={18 + i * 26} y={80 - h} width="16" height={h} rx="4" fill={i === 3 ? `url(#${id}-v)` : T2} />)}
      </g>
      <g transform="translate(250 196) rotate(-12)">
        <path d="M0 0 H70 L92 22 L70 44 H0 Z" fill={`url(#${id}-t)`} filter={`url(#${id}-sh)`} />
        <circle cx="74" cy="22" r="5" fill="#fff" />
        <text x="30" y="28" textAnchor="middle" fontFamily="Space Grotesk, sans-serif" fontWeight="700" fontSize="15" fill="#fff">$ %</text>
      </g>
    </>
  ),
};

export function ServiceArt({ slug }: { slug: string }) {
  const draw = ART[slug];
  return <Frame id={`art-${slug}`}>{draw ? draw(`art-${slug}`) : null}</Frame>;
}
