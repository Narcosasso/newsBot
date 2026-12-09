import { useEffect, useState } from "preact/hooks";
import { api, type NewsItem } from "../api";
import { date, pct, price, trendClass } from "../format";
import { openCard } from "../nav";
import { Flags } from "../flags";
import { Icon, Spinner } from "../ui";

const SEEN_KEY = "pv:news-seen";
export const NEWS_SEEN = "pv:news-seen";

/** Ultima volta che ho aperto Novità (per il pallino sulla campanella). */
export function newsSeenAt(): string {
  try { return localStorage.getItem(SEEN_KEY) ?? ""; } catch { return ""; }
}
function markSeen() {
  try { localStorage.setItem(SEEN_KEY, new Date().toISOString()); } catch { /* niente memoria locale: pazienza */ }
  window.dispatchEvent(new Event(NEWS_SEEN));
}

function dayLabel(iso: string): string {
  const d = new Date(iso), now = new Date();
  const yesterday = new Date(now); yesterday.setDate(now.getDate() - 1);
  if (d.toDateString() === now.toDateString()) return "Oggi";
  if (d.toDateString() === yesterday.toDateString()) return "Ieri";
  return date(iso);
}

/** Novità: gli avvisi degli ultimi 60 giorni (prezzi delle carte seguite e lista desideri), anche quelli la cui
 *  notifica non è arrivata. */
export function NewsScreen({ onClose }: { onClose: () => void }) {
  const [items, setItems] = useState<NewsItem[] | null>(null);
  const [days, setDays] = useState(60);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.news().then((r) => { setItems(r.items); setDays(r.days); markSeen(); })
      .catch((e) => setError((e as Error).message));
  }, []);

  const groups: [string, NewsItem[]][] = [];
  for (const it of items ?? []) {
    const label = dayLabel(it.at);
    const last = groups[groups.length - 1];
    if (last && last[0] === label) last[1].push(it);
    else groups.push([label, [it]]);
  }

  return (
    <div class="sheet">
      <div class="sheet-bar">
        <button class="round" onClick={onClose} aria-label="Chiudi"><Icon name="close" /></button>
        <h1 class="sheet-title">Novità</h1>
        <span class="round-spacer" aria-hidden="true" />
      </div>
      <div class="sheet-body news">
        {error && <p class="error pad">{error}</p>}
        {!items && !error && <Spinner label="Carico le novità…" />}
        {items && items.length === 0 && (
          <div class="empty">
            <Icon name="bell" size={48} />
            <h2>Nessuna novità</h2>
            <p class="muted">Qui trovi gli avvisi degli ultimi {days} giorni: prezzi cambiati delle carte che segui e carte
              della lista desideri scese sotto il tuo prezzo, anche se la notifica non è arrivata.</p>
          </div>
        )}
        {groups.map(([label, rows]) => (
          <section class="news-day">
            <h2 class="news-day-title">{label}</h2>
            <div class="list">
              {rows.map((it) => (
                <button class="list-row news-row" onClick={() => openCard(it.catalog_lang, it.card_id)}>
                  <span class={`news-icon ${it.kind === "wish" ? "wish" : trendClass(it.pct ?? null)}`}>
                    <Icon name={it.kind === "wish" ? "heart" : "bell"} size={18} />
                  </span>
                  <div class="list-main">
                    <div class="strong">{it.name}</div>
                    <div class="muted small">{it.where}{it.where && " · "}{it.kind !== "price" ? "Lista desideri"
                      : it.graded ? <><Icon name="medal" size="1em" /> {it.graded}</> : <Flags codes={it.langs ?? []} />}</div>
                    {it.kind === "price" ? (
                      <div class="news-values">
                        {price(it.old ?? null, it.currency)} → <b>{price(it.new ?? null, it.currency)}</b>
                        {it.pct !== null && it.pct !== undefined && <span class={`news-pct ${trendClass(it.pct)}`}> {pct(it.pct)}</span>}
                      </div>
                    ) : (
                      <div class="news-values">a <b>{price(it.new ?? null)}</b>, sotto i tuoi {price(it.target ?? null)}</div>
                    )}
                    {it.kind === "price" && (
                      <div class={`small ${it.delivered ? "muted" : "news-warn"}`}>
                        {new Date(it.at).toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" })} · {it.delivery}
                      </div>
                    )}
                  </div>
                  <Icon name="chevron" size={18} />
                </button>
              ))}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
