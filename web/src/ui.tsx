import type { ComponentChildren } from "preact";
import { useEffect, useState } from "preact/hooks";
import { type CardRef, openCard } from "./nav";
import type { CardSummary } from "./api";
import { CATALOG_BADGE, rarity, rarityIcon } from "./format";

const PATHS: Record<string, ComponentChildren> = {
  search: (<><circle cx="11" cy="11" r="6.5" /><path d="M16 16l4.5 4.5" /></>),
  grid: (<><rect x="4" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" />
    <rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5" /></>),
  folder: (<path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" />),
  scan: (<><path d="M4 8V5.5A1.5 1.5 0 0 1 5.5 4H8M16 4h2.5A1.5 1.5 0 0 1 20 5.5V8M20 16v2.5a1.5 1.5 0 0 1-1.5 1.5H16M8 20H5.5A1.5 1.5 0 0 1 4 18.5V16" />
    <rect x="8.5" y="7.5" width="7" height="9" rx="1.2" /></>),
  dex: (<><rect x="5" y="3.5" width="11" height="15" rx="1.8" /><path d="M8.5 21h9.5a1.5 1.5 0 0 0 1.5-1.5V7" />
    <circle cx="10.5" cy="11" r="2.4" /></>),
  vault: (<><circle cx="12" cy="12" r="8.5" /><circle cx="12" cy="12" r="3.2" />
    <path d="M12 3.5v3M12 17.5v3M3.5 12h3M17.5 12h3M6 6l2.1 2.1M15.9 15.9L18 18M6 18l2.1-2.1M15.9 8.1L18 6" /></>),
  close: (<path d="M6 6l12 12M18 6L6 18" />),
  back: (<path d="M15 5l-7 7 7 7" />),
  share: (<><path d="M12 15V4M8 8l4-4 4 4" /><path d="M6 11v7.5A1.5 1.5 0 0 0 7.5 20h9a1.5 1.5 0 0 0 1.5-1.5V11" /></>),
  bell: (<><path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z" /><path d="M10 20.5a2 2 0 0 0 4 0" /></>),
  camera: (<><path d="M4 8.5A1.5 1.5 0 0 1 5.5 7h2.3l1.5-2h5.4l1.5 2h2.3A1.5 1.5 0 0 1 20 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5z" />
    <circle cx="12" cy="12.5" r="3.5" /></>),
  brush: (<path d="M14.5 4.5l5 5-7.5 7.5-5-5zM7 12l-2.5 2.5c-1 1-1 4.5-1 4.5s3.5 0 4.5-1L10.5 15.5" />),
  link: (<><path d="M10 14l7-7M12.5 7H17v4.5" /><path d="M17 14v3.5A1.5 1.5 0 0 1 15.5 19h-9A1.5 1.5 0 0 1 5 17.5v-9A1.5 1.5 0 0 1 6.5 7H10" /></>),
  check: (<path d="M5 12.5l4.5 4.5L19 7.5" />),
  chevron: (<path d="M9.5 6l6 6-6 6" />),
  users: (<><circle cx="9" cy="8.5" r="3.2" /><path d="M3.5 19a5.5 5.5 0 0 1 11 0" /><circle cx="16.5" cy="9.5" r="2.6" /><path d="M15.5 14.2a4.6 4.6 0 0 1 5 4.8" /></>),
  heart: (<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z" />),
  sort: (<><path d="M7 5v14M4 16l3 3 3-3" /><path d="M17 19V5M14 8l3-3 3 3" /></>),
  gear: (<><circle cx="12" cy="12" r="3" /><path d="M12 3.5v2.2M12 18.3v2.2M3.5 12h2.2M18.3 12h2.2M6 6l1.6 1.6M16.4 16.4L18 18M6 18l1.6-1.6M16.4 7.6L18 6" /></>),
  chart: (<><path d="M4 19.5h16" /><path d="M6 15l4-4.5 3.5 3L19 7" /><path d="M15.5 7H19v3.5" /></>),
  upload: (<><path d="M12 15V4M8 8l4-4 4 4" /><path d="M5 14v4.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V14" /></>),
  plus: (<path d="M12 5v14M5 12h14" />),
  more: (<><circle cx="6" cy="12" r="1.3" /><circle cx="12" cy="12" r="1.3" /><circle cx="18" cy="12" r="1.3" /></>),
  download: (<><path d="M12 4v11M8 11l4 4 4-4" /><path d="M5 14v4.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V14" /></>),
  edit: (<path d="M5 19h3.5L18.5 9 15 5.5 5 15.5zM13 7.5l3.5 3.5" />),
  trash: (<><path d="M5 7h14M10 7V5h4v2" /><path d="M7 7l1 12.5h8L17 7" /></>),
  minus: (<path d="M5 12h14" />),
  refresh: (<><path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3" /><path d="M19.5 4.5v4h-4" /></>),
  info: (<><circle cx="12" cy="12" r="8.5" /><path d="M12 11v5.5M12 7.8v.4" /></>),
  logout: (<><path d="M14 5H6.5A1.5 1.5 0 0 0 5 6.5v11A1.5 1.5 0 0 0 6.5 19H14" /><path d="M11 12h9M17 9l3 3-3 3" /></>),
  "heart-fill": (<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z" fill="currentColor" />),
  lock: (<><rect x="5" y="10.5" width="14" height="9.5" rx="2" /><path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5" /></>),
  swap: (<><path d="M4 9h15M15.5 5.5L19 9l-3.5 3.5" /><path d="M20 15H5M8.5 11.5L5 15l3.5 3.5" /></>),
  "arrow-up": (<path d="M12 19V5M6.5 10.5L12 5l5.5 5.5" />),
  "arrow-down": (<path d="M12 5v14M6.5 13.5L12 19l5.5-5.5" />),
  "trend-up": (<path d="M6 18L18 6M9.5 6H18v8.5" />),
  "trend-down": (<path d="M6 6l12 12M18 9.5V18H9.5" />),
  "trend-flat": (<path d="M4.5 12h15M14 6.5l5.5 5.5-5.5 5.5" />),
  medal: (<><circle cx="12" cy="14.5" r="5" /><path d="M9 10L6.5 3.5M15 10l2.5-6.5M9.5 3.5h5" /><path d="M12 12.3v4.4" /></>),
};

/** Icona SVG. Con `size="1em"` (o un'altra misura CSS) diventa un'icona nel testo: alta come le lettere e allineata. */
export function Icon({ name, size = 22, label }: { name: string; size?: number | string; label?: string }) {
  const inline = typeof size === "string";
  return (
    <svg class={inline ? "ic-inline" : undefined} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
      stroke-linecap="round" stroke-linejoin="round"
      {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": "true" })}>
      {label && <title>{label}</title>}
      {PATHS[name]}
    </svg>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div class="spinner-wrap">
      <div class="spinner" />
      {label && <p class="muted">{label}</p>}
    </div>
  );
}

export function CardImage({ src, alt, sub, class: cls = "" }: { src: string | null; alt: string; sub?: string | null; class?: string }) {
  const [broken, setBroken] = useState(false);
  // "ready": già sul telefono (nessun effetto); "loaded": appena arrivata (dissolvenza); "loading": riquadro che pulsa.
  const [state, setState] = useState<"loading" | "loaded" | "ready">("loading");
  useEffect(() => { setBroken(false); setState("loading"); }, [src]);
  return src && !broken ? (
    <img class={`card-img ${state} ${cls}`} src={src} alt={alt} loading="lazy" decoding="async"
      ref={(el) => { if (el?.complete && el.naturalWidth && state === "loading") setState("ready"); }}
      onLoad={() => setState((s) => (s === "loading" ? "loaded" : s))} onError={() => setBroken(true)} />
  ) : (
    <div class={`card-img placeholder ${cls}`}>
      <span class="ph-mark"><Icon name="dex" size={26} /></span>
      <span class="ph-name">{alt}</span>
      {sub && <span class="ph-sub">{sub}</span>}
      <span class="ph-note">Foto non disponibile</span>
    </div>
  );
}

/** Simbolo della rarità (● ◆ ★…), con il nome italiano come titolo. */
export function RarityMark({ value }: { value: string | null | undefined }) {
  const icon = rarityIcon(value);
  return icon ? <span class={`rarity-mark ${icon.tone}`} title={rarity(value)}>{icon.glyph}</span> : null;
}

export const cardRefs = (cards: CardSummary[]): CardRef[] => cards.map((c) => ({ lang: c.catalog_lang, id: c.id, image: c.image }));

export function CardTile({ card, dimMissing = false, hideSet = false, list }: {
  card: CardSummary; dimMissing?: boolean; hideSet?: boolean; list?: CardRef[] }) {
  const missing = dimMissing && !card.owned;
  return (
    <button class={`tile ${missing ? "missing" : ""}`} onClick={() => openCard(card.catalog_lang, card.id, list)}>
      <div class="tile-img">
        <CardImage src={card.image} alt={card.name} sub={card.number_label ?? card.number} />
        {!!card.owned && <span class="owned-badge" title="Ce l'hai"><Icon name="check" size="1em" />{card.owned > 1 ? ` ${card.owned}` : ""}</span>}
      </div>
      <span class="tile-name">{card.name}</span>
      <span class="tile-sub">
        {CATALOG_BADGE[card.catalog_lang] && <span class="badge">{CATALOG_BADGE[card.catalog_lang]}</span>}
        {card.number_label ?? card.number ?? ""}
      </span>
      {!hideSet && <span class="tile-sub">{card.set_name}</span>}
    </button>
  );
}

/** Griglia di carte; le frecce della pagina carta scorrono `list` (di solito le carte stesse, nell'ordine mostrato). */
export function CardGrid({ cards, dimMissing = false, hideSet = false, list }: {
  cards: CardSummary[]; dimMissing?: boolean; hideSet?: boolean; list?: CardRef[] }) {
  const refs = list ?? cardRefs(cards);
  return <div class="grid">{cards.map((c) =>
    <CardTile key={`${c.catalog_lang}:${c.id}`} card={c} dimMissing={dimMissing} hideSet={hideSet} list={refs} />)}</div>;
}

export function Header({ title, right }: { title: string; right?: ComponentChildren }) {
  return (
    <header class="screen-head">
      <h1>{title}</h1>
      {right && <div class="head-actions">{right}</div>}
    </header>
  );
}

export type SortOption = { id: string; label: string; desc?: boolean };

/** "Ordina per" con verso crescente / decrescente: il menu nativo dell'iPhone, compatto. */
export function SortBar({ options, value, desc, onChange, compact = false }: {
  options: SortOption[]; value: string; desc: boolean; onChange: (value: string, desc: boolean) => void;
  compact?: boolean;  // solo la freccia del verso: lascia spazio ai filtri sulla stessa riga
}) {
  return (
    <div class={`sortbar ${compact ? "compact" : ""}`}>
      <label class="sort-select">
        <Icon name="sort" size={16} />
        <span>Ordina per</span>
        <select value={value} onChange={(e) => {
          const id = (e.target as HTMLSelectElement).value;
          onChange(id, options.find((o) => o.id === id)?.desc ?? false);
        }}>
          {options.map((o) => <option value={o.id}>{o.label}</option>)}
        </select>
        <b>{options.find((o) => o.id === value)?.label}</b>
      </label>
      <button class="sort-dir" onClick={() => onChange(value, !desc)} aria-label={desc ? "Decrescente" : "Crescente"}>
        <Icon name={desc ? "arrow-down" : "arrow-up"} size="1em" />{compact ? "" : desc ? " decrescente" : " crescente"}
      </button>
    </div>
  );
}

/** Logo del set; se manca (o arriva il retro di una carta, verticale) mostra il simbolo o il codice. */
export function SetLogo({ logo, symbol, code, class: cls = "" }: {
  logo: string | null; symbol?: string | null; code: string; class?: string;
}) {
  const [step, setStep] = useState(0);
  const srcs = [logo, symbol].filter(Boolean) as string[];
  const src = srcs[step];
  if (!src) return <span class={`set-code-badge ${cls}`}>{code.toUpperCase()}</span>;
  return (
    <img class={cls} src={src} alt="" loading="lazy" onError={() => setStep(step + 1)}
      onLoad={(e) => {
        const img = e.target as HTMLImageElement;
        if (img.naturalHeight > img.naturalWidth * 1.2) setStep(step + 1);  // retro carta = immagine mancante
      }} />
  );
}

/** Ordina una copia della lista con la chiave scelta (testi in ordine alfabetico italiano). */
export function sortBy<T>(rows: T[], key: (r: T) => string | number | null | undefined, desc: boolean): T[] {
  const dir = desc ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = key(a), y = key(b);
    if (x === y) return 0;
    if (x === null || x === undefined) return 1;      // valori mancanti sempre in fondo
    if (y === null || y === undefined) return -1;
    return (typeof x === "string" ? x.localeCompare(String(y), "it", { numeric: true }) : x - (y as number)) * dir;
  });
}
