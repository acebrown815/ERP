import type { ReactNode } from "react";

/** Original hero illustrations for /services and /partners, drawn in the site's palette (violet → teal). Colours of
 * cards, lines and text come from the theme's CSS variables (classes `ha-*` in site.css), so both work in light and
 * dark mode. Motion is CSS-only and switches off for people who prefer reduced motion. */
const V1 = "#7c6bff";
const V2 = "#5545ce";
const T1 = "#087e96";
const T2 = "#7de5e2";

function Defs({ id }: { id: string }) {
  return (
    <defs>
      <linearGradient id={`${id}-v`} x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stopColor={V1} />
        <stop offset="1" stopColor={V2} />
      </linearGradient>
      <linearGradient id={`${id}-t`} x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stopColor={T2} />
        <stop offset="1" stopColor={T1} />
      </linearGradient>
      <radialGradient id={`${id}-glow`}>
        <stop offset="0" stopColor={V1} stopOpacity=".35" />
        <stop offset="1" stopColor={V1} stopOpacity="0" />
      </radialGradient>
      <filter id={`${id}-sh`} x="-30%" y="-30%" width="160%" height="180%">
        <feDropShadow
          dx="0"
          dy="8"
          stdDeviation="9"
          floodColor={V2}
          floodOpacity=".18"
        />
      </filter>
    </defs>
  );
}

/** A small white glyph centred on (0, 0), about 14 units across. */
const GLYPHS: Record<string, ReactNode> = {
  spark: (
    <path
      d="M0 -8 L2.2 -2.2 L8 0 L2.2 2.2 L0 8 L-2.2 2.2 L-8 0 L-2.2 -2.2 Z"
      fill="#fff"
    />
  ),
  chat: (
    <>
      <rect x="-7" y="-6" width="14" height="10" rx="3" fill="#fff" />
      <path d="M-3 4 L-5 8 L1 4 Z" fill="#fff" />
    </>
  ),
  bars: (
    <g fill="#fff">
      <rect x="-7" y="0" width="3.5" height="7" rx="1" />
      <rect x="-1.75" y="-4" width="3.5" height="11" rx="1" />
      <rect x="3.5" y="-8" width="3.5" height="15" rx="1" />
    </g>
  ),
  grid: (
    <g fill="#fff">
      <rect x="-7" y="-7" width="6" height="6" rx="1.5" />
      <rect x="1" y="-7" width="6" height="6" rx="1.5" opacity=".7" />
      <rect x="-7" y="1" width="6" height="6" rx="1.5" opacity=".7" />
      <rect x="1" y="1" width="6" height="6" rx="1.5" />
    </g>
  ),
  cloud: (
    <path
      d="M-7 5 a4 4 0 0 1 0.5 -8 a5.5 5.5 0 0 1 10.5 1 a3.6 3.6 0 0 1 0.5 7 Z"
      fill="#fff"
    />
  ),
  shield: (
    <>
      <path
        d="M0 -8 L7 -5 V0 C7 4.5 3.5 7.2 0 8.4 C-3.5 7.2 -7 4.5 -7 0 V-5 Z"
        fill="#fff"
      />
      <path
        d="M-3 0 l2.2 2.2 l4 -4.4"
        stroke={V2}
        strokeWidth="1.8"
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </>
  ),
};

const SATELLITES = [
  { label: "AI agents", glyph: "spark", tone: "v" },
  { label: "AI training", glyph: "chat", tone: "t" },
  { label: "Data & ML", glyph: "bars", tone: "v" },
  { label: "Enterprise", glyph: "grid", tone: "t" },
  { label: "Cloud", glyph: "cloud", tone: "v" },
  { label: "Security", glyph: "shield", tone: "t" },
];

/** /services: one team at the centre, every service around it, work flowing between them. */
export function ServicesHeroArt() {
  const id = "svh";
  const cx = 280;
  const cy = 220;
  const r = 158;
  const points = SATELLITES.map((_, i) => {
    const a = ((-90 + i * 60) * Math.PI) / 180;
    return {
      x: Math.round(cx + r * Math.cos(a)),
      y: Math.round(cy + r * Math.sin(a)),
    };
  });
  return (
    <svg
      viewBox="0 0 560 440"
      className="hero-art"
      role="img"
      aria-label="Our services connected around one team: AI agents, AI training, data and machine learning, enterprise platforms, cloud and security"
    >
      <Defs id={id} />
      <circle cx={cx} cy={cy} r="120" fill={`url(#${id}-glow)`} />
      <g className="ha-spin" style={{ transformOrigin: `${cx}px ${cy}px` }}>
        <circle cx={cx} cy={cy} r={r} className="ha-orbit" />
        <circle cx={cx} cy={cy - r} r="4" fill={V1} />
        <circle cx={cx + r} cy={cy} r="3" fill={T1} />
      </g>
      <circle cx={cx} cy={cy} r="94" className="ha-orbit ha-orbit-inner" />

      {points.map((p, i) => (
        <line
          key={`l${i}`}
          x1={cx}
          y1={cy}
          x2={p.x}
          y2={p.y}
          className="ha-flow"
          style={{ animationDelay: `${i * -0.27}s` }}
        />
      ))}

      <polygon
        points={`${cx},${cy - 58} ${cx + 50},${cy - 29} ${cx + 50},${cy + 29} ${cx},${cy + 58} ${cx - 50},${cy + 29} ${cx - 50},${cy - 29}`}
        fill={`url(#${id}-v)`}
        filter={`url(#${id}-sh)`}
      />
      <text
        x={cx}
        y={cy + 9}
        textAnchor="middle"
        className="ha-display"
        fontSize="26"
        fontWeight="700"
        fill="#fff"
      >
        {"</>"}
      </text>

      {SATELLITES.map((s, i) => {
        const p = points[i] ?? { x: cx, y: cy };
        return (
          <g key={s.label} transform={`translate(${p.x} ${p.y})`}>
            <g className="ha-bob" style={{ animationDelay: `${i * -1}s` }}>
              <rect
                x="-64"
                y="-23"
                width="128"
                height="46"
                rx="14"
                className="ha-card"
                filter={`url(#${id}-sh)`}
              />
              <circle cx="-40" cy="0" r="14" fill={`url(#${id}-${s.tone})`} />
              <g transform="translate(-40 0)">{GLYPHS[s.glyph]}</g>
              <text
                x="-19"
                y="4.5"
                className="ha-text"
                fontSize="13"
                fontWeight="700"
              >
                {s.label}
              </text>
            </g>
          </g>
        );
      })}

      <g
        transform="translate(14 205)"
        className="ha-bob"
        style={{ animationDelay: "-2.5s" }}
      >
        <rect
          width="104"
          height="32"
          rx="16"
          className="ha-card"
          filter={`url(#${id}-sh)`}
        />
        <circle cx="17" cy="16" r="9" fill={`url(#${id}-t)`} />
        <path
          d="M13 16 l3 3 l5 -6"
          stroke="#fff"
          strokeWidth="2"
          fill="none"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <text
          x="33"
          y="20.5"
          className="ha-text"
          fontSize="12"
          fontWeight="700"
        >
          Shipped
        </text>
      </g>
      <g
        transform="translate(442 205)"
        className="ha-bob"
        style={{ animationDelay: "-4s" }}
      >
        <rect
          width="104"
          height="32"
          rx="16"
          className="ha-card"
          filter={`url(#${id}-sh)`}
        />
        <path
          d="M14 21 L24 15 L32 18 L44 9"
          stroke={T1}
          strokeWidth="2.4"
          fill="none"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <text
          x="52"
          y="20.5"
          className="ha-text"
          fontSize="12"
          fontWeight="700"
        >
          Insight
        </text>
      </g>
    </svg>
  );
}

const PEOPLE = [
  { skill: "Finance", tone: "v" },
  { skill: "Writing", tone: "t" },
  { skill: "Software", tone: "v" },
];

/** /partners: professionals with their own skills, connected to us; together they review AI work and deliver
 * client projects, with shares agreed up front. */
export function PartnersHeroArt() {
  const id = "pth";
  const hub = { x: 292, y: 168 };
  return (
    <svg
      viewBox="0 0 520 330"
      className="hero-art"
      role="img"
      aria-label="Professionals with different skills connected to our team, reviewing AI responses and delivering client projects with agreed shares"
    >
      <Defs id={id} />
      <circle cx={hub.x} cy={hub.y} r="90" fill={`url(#${id}-glow)`} />

      {PEOPLE.map((_, i) => {
        const y = 36 + i * 92 + 28;
        return (
          <path
            key={`p${i}`}
            d={`M196 ${y} C 240 ${y}, 240 ${hub.y}, ${hub.x - 40} ${hub.y}`}
            className="ha-flow"
            fill="none"
            style={{ animationDelay: `${i * -0.4}s` }}
          />
        );
      })}
      <path
        d={`M${hub.x + 38} ${hub.y - 14} C 340 ${hub.y - 40}, 330 84, 352 84`}
        className="ha-flow"
        fill="none"
      />
      <path
        d={`M${hub.x + 38} ${hub.y + 14} C 340 ${hub.y + 40}, 330 238, 352 238`}
        className="ha-flow"
        fill="none"
        style={{ animationDelay: "-.6s" }}
      />

      {PEOPLE.map((p, i) => (
        <g key={p.skill} transform={`translate(24 ${36 + i * 92})`}>
          <g className="ha-bob" style={{ animationDelay: `${i * -1.3}s` }}>
            <rect
              width="172"
              height="56"
              rx="16"
              className="ha-card"
              filter={`url(#${id}-sh)`}
            />
            <circle cx="30" cy="28" r="17" fill={`url(#${id}-${p.tone})`} />
            <circle cx="30" cy="23" r="6" fill="#fff" />
            <path d="M19 38 a11 9 0 0 1 22 0 Z" fill="#fff" />
            <rect
              x="58"
              y="15"
              width="64"
              height="7"
              rx="3.5"
              className="ha-bar"
            />
            <rect
              x="58"
              y="31"
              width={p.skill.length * 7.4 + 20}
              height="16"
              rx="8"
              className="ha-chip"
            />
            <text
              x="68"
              y="43"
              className="ha-accent"
              fontSize="11"
              fontWeight="700"
            >
              {p.skill}
            </text>
          </g>
        </g>
      ))}

      <circle
        cx={hub.x}
        cy={hub.y}
        r="40"
        fill={`url(#${id}-v)`}
        filter={`url(#${id}-sh)`}
      />
      <circle
        cx={hub.x - 8}
        cy={hub.y}
        r="13"
        stroke="#fff"
        strokeWidth="3.5"
        fill="none"
      />
      <circle
        cx={hub.x + 8}
        cy={hub.y}
        r="13"
        stroke={T2}
        strokeWidth="3.5"
        fill="none"
      />

      <g transform="translate(352 24)">
        <g className="ha-bob" style={{ animationDelay: "-2s" }}>
          <rect
            width="148"
            height="118"
            rx="16"
            className="ha-card"
            filter={`url(#${id}-sh)`}
          />
          <text
            x="16"
            y="27"
            className="ha-text"
            fontSize="12"
            fontWeight="700"
          >
            Rate the AI answer
          </text>
          <rect
            x="16"
            y="40"
            width="116"
            height="7"
            rx="3.5"
            className="ha-bar"
          />
          <rect
            x="16"
            y="53"
            width="88"
            height="7"
            rx="3.5"
            className="ha-bar"
          />
          <rect
            x="16"
            y="66"
            width="102"
            height="7"
            rx="3.5"
            className="ha-bar"
          />
          {[0, 1, 2, 3, 4].map((k) => (
            <path
              key={k}
              transform={`translate(${24 + k * 20} 96)`}
              d="M0 -7 L2.1 -2.2 L7 -2.2 L3 1 L4.5 6 L0 3 L-4.5 6 L-3 1 L-7 -2.2 L-2.1 -2.2 Z"
              fill={k < 4 ? "#f5b544" : "none"}
              stroke={k < 4 ? "#f5b544" : "#c9cfdd"}
              strokeWidth="1.2"
              strokeLinejoin="round"
            />
          ))}
        </g>
      </g>

      <g transform="translate(352 180)">
        <g className="ha-bob" style={{ animationDelay: "-3.2s" }}>
          <rect
            width="148"
            height="118"
            rx="16"
            className="ha-card"
            filter={`url(#${id}-sh)`}
          />
          <text
            x="16"
            y="27"
            className="ha-text"
            fontSize="12"
            fontWeight="700"
          >
            Client project
          </text>
          <line x1="22" y1="46" x2="126" y2="46" className="ha-track" />
          <line
            x1="22"
            y1="46"
            x2="74"
            y2="46"
            stroke={T1}
            strokeWidth="4"
            strokeLinecap="round"
          />
          {[22, 74, 126].map((x, k) => (
            <circle
              key={x}
              cx={x}
              cy="46"
              r="6"
              fill={k < 2 ? T1 : "none"}
              className={k < 2 ? undefined : "ha-ring"}
            />
          ))}
          <text
            x="16"
            y="78"
            className="ha-muted"
            fontSize="10.5"
            fontWeight="700"
          >
            SHARES AGREED
          </text>
          <rect
            x="16"
            y="88"
            width="66"
            height="12"
            rx="6"
            fill={`url(#${id}-v)`}
          />
          <rect
            x="85"
            y="88"
            width="47"
            height="12"
            rx="6"
            fill={`url(#${id}-t)`}
          />
        </g>
      </g>

      <g
        transform="translate(202 290)"
        className="ha-bob"
        style={{ animationDelay: "-1s" }}
      >
        <rect
          width="138"
          height="30"
          rx="15"
          className="ha-card"
          filter={`url(#${id}-sh)`}
        />
        <circle cx="16" cy="15" r="8.5" fill={`url(#${id}-v)`} />
        <path
          d="M12.5 15 l2.6 2.6 l4.6 -5"
          stroke="#fff"
          strokeWidth="1.9"
          fill="none"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <text
          x="31"
          y="19.5"
          className="ha-text"
          fontSize="11.5"
          fontWeight="700"
        >
          Written agreement
        </text>
      </g>
    </svg>
  );
}
