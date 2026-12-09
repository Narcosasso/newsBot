// Bandiere delle lingue come piccole icone SVG uniformi (4:3, alte quanto il testo, angoli arrotondati e un filo
// di bordo così le bandiere bianche si vedono su ogni fondo). Disegni semplificati: devono leggersi a 12-16 px.
import type { ComponentChildren } from "preact";

const W = 24;
const H = 18;

function stripesV(colors: string[]) {
  const w = W / colors.length;
  return colors.map((c, i) => <rect x={i * w} y="0" width={w + 0.01} height={H} fill={c} />);
}

function stripesH(colors: string[], heights?: number[]) {
  let y = 0;
  return colors.map((c, i) => {
    const h = heights ? heights[i] : H / colors.length;
    const r = <rect x="0" y={y} width={W} height={h + 0.01} fill={c} />;
    y += h;
    return r;
  });
}

function star(cx: number, cy: number, r: number) {
  const pts = [];
  for (let i = 0; i < 10; i++) {
    const a = -Math.PI / 2 + (i * Math.PI) / 5;
    const rr = i % 2 === 0 ? r : r * 0.4;
    pts.push(`${(cx + rr * Math.cos(a)).toFixed(2)},${(cy + rr * Math.sin(a)).toFixed(2)}`);
  }
  return <polygon points={pts.join(" ")} fill="#FFDE00" />;
}

const DRAW: Record<string, () => ComponentChildren> = {
  it: () => stripesV(["#009246", "#FFFFFF", "#CE2B37"]),
  fr: () => stripesV(["#0055A4", "#FFFFFF", "#EF4135"]),
  de: () => stripesH(["#000000", "#DD0000", "#FFCE00"]),
  es: () => stripesH(["#AA151B", "#F1BF00", "#AA151B"], [4.5, 9, 4.5]),
  pt: () => (<>
    <rect width={W} height={H} fill="#DA291C" />
    <rect width="9.6" height={H} fill="#046A38" />
    <circle cx="9.6" cy="9" r="3.2" fill="#FFE900" />
    <circle cx="9.6" cy="9" r="1.7" fill="#DA291C" />
  </>),
  en: () => (<>
    <rect width={W} height={H} fill="#012169" />
    <path d="M0 0L24 18M24 0L0 18" stroke="#FFFFFF" stroke-width="3.6" />
    <path d="M0 0L24 18M24 0L0 18" stroke="#C8102E" stroke-width="1.3" />
    <path d="M12 0v18M0 9h24" stroke="#FFFFFF" stroke-width="5.4" />
    <path d="M12 0v18M0 9h24" stroke="#C8102E" stroke-width="3" />
  </>),
  us: () => (<>
    <rect width={W} height={H} fill="#FFFFFF" />
    {Array.from({ length: 7 }, (_, i) => <rect y={(i * 2 * H) / 13} width={W} height={H / 13 + 0.01} fill="#B22234" />)}
    <rect width="10.4" height={(7 * H) / 13} fill="#3C3B6E" />
    {[[2.2, 2.2], [5.2, 2.2], [8.2, 2.2], [3.7, 4.8], [6.7, 4.8], [2.2, 7.4], [5.2, 7.4], [8.2, 7.4]].map(([x, y]) =>
      <circle cx={x} cy={y} r="0.65" fill="#FFFFFF" />)}
  </>),
  ja: () => (<>
    <rect width={W} height={H} fill="#FFFFFF" />
    <circle cx="12" cy="9" r="5.2" fill="#BC002D" />
  </>),
  ko: () => (<>
    <rect width={W} height={H} fill="#FFFFFF" />
    <path d="M7.6 9a4.4 4.4 0 0 1 8.8 0z" fill="#CD2E3A" />
    <path d="M7.6 9a4.4 4.4 0 0 0 8.8 0z" fill="#0047A0" />
    <g stroke="#000000" stroke-width="1.1">
      <path d="M3 4.2l2.4-1.8M3.6 5l2.4-1.8" /><path d="M21 4.2l-2.4-1.8M20.4 5l-2.4-1.8" />
      <path d="M3 13.8l2.4 1.8M3.6 13l2.4 1.8" /><path d="M21 13.8l-2.4 1.8M20.4 13l-2.4 1.8" />
    </g>
  </>),
  zh: () => (<>
    <rect width={W} height={H} fill="#DE2910" />
    {star(5, 5, 3)}
    {[[9.6, 2.2], [11.4, 4.2], [11.4, 6.9], [9.6, 8.8]].map(([x, y]) => star(x, y, 1))}
  </>),
};
DRAW.gb = DRAW.en;
DRAW.jp = DRAW.ja;
DRAW.kr = DRAW.ko;
DRAW.cn = DRAW.zh;

/** Nomi italiani per il titolo (al passaggio del mouse) e per gli screen reader. */
export const FLAG_NAMES: Record<string, string> = {
  it: "Italiano", en: "Inglese", de: "Tedesco", fr: "Francese", es: "Spagnolo", pt: "Portoghese", ja: "Giapponese",
  ko: "Coreano", zh: "Cinese", us: "Stati Uniti",
};

export function Flag({ code, label }: { code: string; label?: string }) {
  const draw = DRAW[code];
  const name = label ?? FLAG_NAMES[code] ?? code.toUpperCase();
  if (!draw) return <span class="flag-text" title={name}>{code.toUpperCase()}</span>;
  // Angoli arrotondati via CSS (overflow nascosto): niente clipPath, così non ci sono id duplicati nella pagina.
  return (
    <svg class="flag" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={name}>
      <title>{name}</title>
      {draw()}
      <rect x="0.4" y="0.4" width={W - 0.8} height={H - 0.8} rx="2.1" fill="none" class="flag-line" />
    </svg>
  );
}

/** Più bandiere di fila (es. le lingue di un prezzo sorvegliato). */
export function Flags({ codes }: { codes: string[] }) {
  return <span class="flags">{codes.map((c) => <Flag code={c} />)}</span>;
}
