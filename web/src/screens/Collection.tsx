import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { api, cached, type ChecklistResult, type CollectionDetail, type CollectionItem, type CollectionSummary, type ImportReport } from "../api";
import { CATALOG_BADGE, CONDITIONS, date, dayMonth, gain, pct, plural, price, trendClass } from "../format";
import { COLLECTION_CHANGED, go, openCard } from "../nav";
import { Flag, FLAG_NAMES } from "../flags";
import { CardImage, Header, Icon, RarityMark, SortBar, type SortOption, Spinner, sortBy } from "../ui";
import { ChecklistImport, ImportChooser } from "./ImportList";
import { SettingsSheet } from "./Settings";
import { TrackedList } from "./Tracked";
import { NEWS_SEEN, newsSeenAt } from "../seen";
import { PriceChart } from "../chart";

const SORTS: SortOption[] = [
  { id: "value", label: "Valore totale", desc: true },
  { id: "unit", label: "Prezzo per carta", desc: true },
  { id: "name", label: "Nome" },
  { id: "set", label: "Set e numero" },
  { id: "rarity", label: "Rarità" },
  { id: "qty", label: "Quantità", desc: true },
  { id: "recent", label: "Data di aggiunta", desc: true },
];
// Grafico del valore aperto o chiuso: la scelta resta sul dispositivo. Senza scelta: chiuso sul telefono (le prime
// carte si vedono senza scorrere), aperto su schermi più larghi.
const CHART_KEY = "pv-value-chart";
function chartOpenDefault(): boolean {
  try {
    const v = localStorage.getItem(CHART_KEY);
    if (v === "open" || v === "closed") return v === "open";
  } catch { /* archiviazione non disponibile */ }
  return window.matchMedia("(min-width: 600px)").matches;
}
function rememberChart(open: boolean): void {
  try { localStorage.setItem(CHART_KEY, open ? "open" : "closed"); } catch { /* vale fino alla chiusura */ }
}

// Ordinamento e filtri restano uguali tornando da una carta.
const view = { sort: "value", desc: true, lang: "all", dupes: false };
const FOLLOWED = -1; // "collezione" speciale: le carte seguite

// Si ricorda la collezione aperta tornando da una carta.
// Si ricorda anche riaprendo l'app (così la collezione compare subito dalla copia salvata).
let lastSelected: number | null = (() => {
  try { const v = Number(localStorage.getItem("pv:collection")); return Number.isFinite(v) && v !== 0 ? v : null; } catch { return null; }
})();

export function CollectionScreen() {
  const [list, setList] = useState<CollectionSummary[] | null>(() => cached.collections()?.collections ?? null);
  const [selected, setSelected] = useState<number | null>(() => lastSelected ?? cached.collections()?.collections[0]?.id ?? null);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [importing, setImporting] = useState(false);
  const [settings, setSettings] = useState(false);
  const [chooser, setChooser] = useState(false);
  const [pasting, setPasting] = useState(false);
  const [listResult, setListResult] = useState<ChecklistResult | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const loadList = () =>
    api.collections().then((r) => {
      setList(r.collections);
      setSelected((cur) => {
        const keep = cur === FOLLOWED || r.collections.some((c) => c.id === cur);
        return keep ? cur : r.collections[0]?.id ?? null;
      });
    }).catch((e) => setError((e as Error).message));

  useEffect(() => { loadList(); }, []);
  // pallino sulla campanella se c'è un avviso più recente dell'ultima apertura di Novità
  const [fresh, setFresh] = useState(false);
  useEffect(() => {
    const seen = Date.parse(newsSeenAt()) || 0;
    api.news().then((r) => setFresh(r.items.some((it) => Date.parse(it.at) > seen))).catch(() => {});
    const off = () => setFresh(false);
    window.addEventListener(NEWS_SEEN, off);
    return () => window.removeEventListener(NEWS_SEEN, off);
  }, []);
  useEffect(() => {
    lastSelected = selected;
    try { if (selected !== null) localStorage.setItem("pv:collection", String(selected)); } catch { /* niente */ }
  }, [selected]);

  const onFile = async (e: Event) => {
    const input = e.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = "";
    if (!file) return;
    setImporting(true);
    setError(null);
    try {
      const r = await api.importCollection(await file.text());
      setReport(r);
      setSelected(r.collection_id);
      await loadList();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setImporting(false);
    }
  };

  return (
    <>
      <Header title="Collezione" right={<>
        <button class="round bell" onClick={() => go("novita")} aria-label={fresh ? "Novità (ce ne sono di nuove)" : "Novità"}>
          <Icon name="bell" />{fresh && <span class="bell-dot" />}
        </button>
        <button class="round" onClick={() => setChooser(true)} aria-label="Importa"><Icon name="upload" /></button>
        <button class="round" onClick={() => setSettings(true)} aria-label="Impostazioni"><Icon name="gear" /></button>
      </>} />
      <input ref={fileInput} type="file" accept=".json,application/json" hidden onChange={onFile} />

      {importing && <Spinner label="Importo la collezione…" />}
      {error && <p class="error pad">{error}</p>}
      {!list && !error && <Spinner />}

      {list && list.length === 0 && !importing && (
        <div class="empty">
          <Icon name="folder" size={40} />
          <h2>La tua collezione è vuota</h2>
          <p class="muted">Importa il file di MyDex o incolla una lista di Pullaxy, oppure apri una carta e tocca <b>Aggiungi alla collezione</b>.</p>
          <button class="btn primary" onClick={() => setChooser(true)}><Icon name="upload" size={18} /> Importa</button>
        </div>
      )}

      {list && (list.length > 0 || selected === FOLLOWED) && (
        <div class="chips">
          {list.map((c) => (
            <button class={`chip ${selected === c.id ? "on" : ""}`} onClick={() => setSelected(c.id)}>{c.kind === "wishlist" && <><Icon name="heart-fill" size="1em" /> </>}{c.name}</button>
          ))}
          <button class={`chip ${selected === FOLLOWED ? "on" : ""}`} onClick={() => setSelected(FOLLOWED)}><Icon name="bell" size="1em" /> Seguite</button>
        </div>
      )}
      {list && list.length === 0 && selected !== FOLLOWED && (
        <button class="link-more" onClick={() => setSelected(FOLLOWED)}>Vedi le carte che segui ›</button>
      )}

      {selected === FOLLOWED && <TrackedList />}
      {selected !== null && selected !== FOLLOWED && (
        <CollectionView key={selected} id={selected} onChanged={loadList} />
      )}

      {report && <ImportResult report={report} onClose={() => setReport(null)} />}
      {chooser && <ImportChooser onClose={() => setChooser(false)}
        onFile={() => { setChooser(false); fileInput.current?.click(); }}
        onList={() => { setChooser(false); setPasting(true); }} />}
      {pasting && <ChecklistImport collections={list ?? []} onClose={() => setPasting(false)}
        onDone={async (r) => { setPasting(false); setListResult(r); setSelected(r.collection_id); await loadList(); }} />}
      {listResult && (
        <div class="modal" onClick={() => setListResult(null)}>
          <div class="modal-card" onClick={(e) => e.stopPropagation()}>
            <h2>Lista importata</h2>
            {listResult.owned > 0 && <p><Icon name="check" size="1em" /> {plural(listResult.owned, "carta segnata", "carte segnate")} come tue in <b>{listResult.collection_name}</b>.</p>}
            {listResult.wished > 0 && <p><Icon name="heart-fill" size="1em" /> {plural(listResult.wished, "carta", "carte")} nella lista desideri.</p>}
            {listResult.skipped > 0 && <p class="muted small">{plural(listResult.skipped, "carta era", "carte erano")} già in collezione: non le ho toccate.</p>}
            <p class="muted small">Foto e prezzi arrivano in qualche secondo.</p>
            <button class="btn primary" onClick={() => setListResult(null)}>Ok</button>
          </div>
        </div>
      )}
      {settings && <SettingsSheet onClose={() => setSettings(false)} />}
    </>
  );
}

function CollectionView({ id, onChanged }: { id: number; onChanged: () => void }) {
  const [data, setData] = useState<CollectionDetail | null>(() => cached.collection(id) ?? null);
  const [error, setError] = useState<string | null>(null);
  const [sort, setSort] = useState(view.sort);
  const [desc, setDesc] = useState(view.desc);
  const [lang, setLang] = useState(view.lang);
  const [dupes, setDupes] = useState(view.dupes);
  const [q, setQ] = useState("");
  const [onlyReview, setOnlyReview] = useState(false);
  const [menu, setMenu] = useState(false);
  const [chartOpen, setChartOpen] = useState(chartOpenDefault);
  const toggleChart = () => { rememberChart(!chartOpen); setChartOpen(!chartOpen); };
  useEffect(() => { Object.assign(view, { sort, desc, lang, dupes }); }, [sort, desc, lang, dupes]);

  const load = () => api.collection(id).then(setData).catch((e) => setError((e as Error).message));

  useEffect(() => { load(); }, [id]);
  useEffect(() => {
    window.addEventListener(COLLECTION_CHANGED, load);
    return () => window.removeEventListener(COLLECTION_CHANGED, load);
  }, [id]);
  // Dopo un import i prezzi arrivano in qualche secondo: ricarico finché non ci sono tutti.
  useEffect(() => {
    if (!data?.pending_prices) return;
    const t = setTimeout(load, 4000);
    return () => clearTimeout(t);
  }, [data]);

  const items = useMemo(() => {
    if (!data) return [];
    const needle = q.trim().toLowerCase();
    const rows = data.items.filter((i) => (lang === "all" || i.lang === lang) && (!onlyReview || i.needs_review)
      && (!dupes || i.quantity > 1)
      && (!needle || `${i.name} ${i.set_name ?? ""} ${i.number_label ?? ""} ${i.rarity ?? ""}`.toLowerCase().includes(needle)));
    const num = (i: CollectionItem) => parseInt(i.number_label ?? "", 10) || 0;
    const keys: Record<string, (i: CollectionItem) => string | number | null> = {
      value: (i) => i.total, unit: (i) => i.unit_price, name: (i) => i.name,
      set: (i) => `${i.set_name ?? ""} ${String(num(i)).padStart(4, "0")}`, rarity: (i) => i.rarity,
      qty: (i) => i.quantity, recent: (i) => i.added_at,
    };
    return sortBy(rows, keys[sort] ?? keys.value, desc);
  }, [data, sort, desc, lang, q, onlyReview, dupes]);

  if (error && !data) return <p class="error pad">{error}</p>;
  if (!data) return <Spinner />;

  const langs = [...new Set(data.items.map((i) => i.lang))];
  const review = data.items.filter((i) => i.needs_review).length;
  // Variazione a parità di carte: primo e ultimo giorno del grafico (le carte aggiunte non contano come guadagno).
  const first = data.history[0];
  const last = data.history[data.history.length - 1];
  const change = data.history.length > 1 && first.value ? ((last.value - first.value) / first.value) * 100 : null;

  const rename = async () => {
    const name = prompt("Nuovo nome della collezione", data.name)?.trim();
    if (!name || name === data.name) return;
    await api.renameCollection(id, name);
    await load();
    onChanged();
  };
  const remove = async () => {
    if (!confirm(`Eliminare «${data.name}» e le sue ${data.cards} carte? Non si può annullare.`)) return;
    await api.deleteCollection(id);
    onChanged();
  };
  const refresh = async () => {
    await api.refreshCollection(id);
    setData({ ...data, pending_prices: data.unique });
    setTimeout(load, 4000);
  };

  return (
    <>
      <section class="value-card">
        <div class="value-head">
          <div class="value-label">Valore della collezione</div>
          <div class="head-actions">
            {data.history.length > 1 && (
              <button class={`round small ${chartOpen ? "on" : ""}`} onClick={toggleChart} aria-expanded={chartOpen}
                aria-controls="value-chart" aria-label={chartOpen ? "Nascondi il grafico" : "Mostra il grafico"}>
                <Icon name="chart" size={18} />
              </button>
            )}
            <button class="round small" onClick={() => setMenu(true)} aria-label="Altre azioni"><Icon name="more" size={20} /></button>
          </div>
        </div>
        <div class="value-line">
          <div class="value-main">{price(data.value)}</div>
          {change !== null && (
            <span class={`trend ${trendClass(change)}`}>{pct(change)} <small>dal {date(first.day)}</small></span>
          )}
        </div>
        <div class="value-sub">
          {plural(data.cards, "carta", "carte")} · {plural(data.unique, "diversa", "diverse")}
          {data.kind !== "wishlist" && <> · {data.visibility === "friends" ? <><Icon name="users" size="1em" /> vista dagli amici</> : <><Icon name="lock" size="1em" /> privata</>}</>}
          {data.unpriced > 0 && !data.pending_prices && <> · {data.unpriced} senza prezzo</>}
        </div>
        {data.purchase && (() => {
          const p = data.purchase;
          const g = gain(p.value, p.value - p.gain);
          return (
            <p class="value-gain">
              Spesa {price(p.spent)} per {plural(p.cards, "carta", "carte")}
              {p.cards - p.unpriced > 0 && <> · <strong class={g.cls}>{g.text}</strong></>}
              {p.unpriced > 0 && <small> ({plural(p.unpriced, "carta", "carte")} senza prezzo di oggi non confrontate)</small>}
            </p>
          );
        })()}
        {chartOpen && data.history.length > 1 && (
          <div id="value-chart" class="value-chart">
            <PriceChart points={data.history} height={90} />
            <p class="value-note">Le carte che hai oggi, ai prezzi di ogni giorno.
              {data.history_estimated > 0 && data.history_estimated_until && <> {plural(data.history_estimated, "carta", "carte")} con
                prezzo stimato prima del {dayMonth(data.history_estimated_until)} (vale il primo prezzo noto).</>}
            </p>
            {data.unpriced > 0 && !data.pending_prices && (
              <p class="value-note">{plural(data.unpriced, "carta", "carte")} senza prezzo su Cardmarket: non conteggiate.</p>
            )}
          </div>
        )}
        {data.pending_prices > 0 && <p class="value-note"><span class="dot" /> Aggiorno i prezzi di {plural(data.pending_prices, "carta", "carte")}…</p>}
      </section>

      {menu && (
        <div class="modal" onClick={() => setMenu(false)}>
          <div class="modal-card" onClick={(e) => e.stopPropagation()}>
            <h2>{data.name}</h2>
            <div class="action-list">
              <button onClick={() => { setMenu(false); refresh(); }}><Icon name="refresh" size={20} /> Aggiorna prezzi e foto</button>
              <a href={api.exportUrl(id)} download onClick={() => setMenu(false)}><Icon name="download" size={20} /> Esporta in CSV (Excel)</a>
              {data.kind !== "wishlist" && (
                <button onClick={async () => {
                  const r = await api.privacy(id, { visibility: data.visibility === "friends" ? "private" : "friends" });
                  setData({ ...data, ...r });
                }}>{data.visibility === "friends" ? <><Icon name="users" size="1em" /> Visibile agli amici · rendi privata</> : <><Icon name="lock" size="1em" /> Privata · mostra agli amici</>}</button>
              )}
              {data.kind !== "wishlist" && data.visibility === "friends" && (
                <button onClick={async () => {
                  const r = await api.privacy(id, { show_values: !data.show_values });
                  setData({ ...data, ...r });
                }}>{data.show_values ? "€ Gli amici vedono i valori · nascondi" : "€ Valori nascosti agli amici · mostra"}</button>
              )}
              <button onClick={() => { setMenu(false); rename(); }}><Icon name="edit" size={20} /> Rinomina</button>
              <button class="danger" onClick={() => { setMenu(false); remove(); }}><Icon name="trash" size={20} /> Elimina collezione</button>
            </div>
            <button class="btn" onClick={() => setMenu(false)}>Chiudi</button>
          </div>
        </div>
      )}

      {review > 0 && (
        <button class={`banner review ${onlyReview ? "on" : ""}`} onClick={() => setOnlyReview(!onlyReview)}>
          <b>{plural(review, "carta da verificare", "carte da verificare")}</b>: abbinate per nome durante l'import.
          {onlyReview ? " Tocca per vederle tutte." : " Tocca per vederle."}
        </button>
      )}

      <div class="searchbar small">
        <Icon name="search" size={18} />
        <input type="search" placeholder="Cerca nella collezione" value={q}
          onInput={(e) => setQ((e.target as HTMLInputElement).value)} />
      </div>
      <div class="filter-row">
        <SortBar compact options={SORTS} value={sort} desc={desc} onChange={(s, d) => { setSort(s); setDesc(d); }} />
        <button class={`chip ${dupes ? "on" : ""}`} onClick={() => setDupes(!dupes)}>Doppioni</button>
        {langs.length > 1 && <span class="chip-sep" />}
        {langs.length > 1 && ["all", ...langs].map((l) => (
          <button class={`chip ${lang === l ? "on" : ""}`} onClick={() => setLang(l)}>
            {l === "all" ? "Tutte le lingue" : FLAG_NAMES[l] ?? l.toUpperCase()}
          </button>
        ))}
      </div>
      {(q || dupes || lang !== "all" || onlyReview) && (
        <p class="muted small pad">{items.length} {items.length === 1 ? "carta" : "carte"} · valore {price(items.reduce((s, i) => s + (i.total ?? 0), 0))}</p>
      )}

      {items.length === 0 && <p class="muted pad">Nessuna carta con questi filtri.</p>}
      <div class="grid">
        {items.map((i) => (
          <button class="tile" onClick={() => openCard(i.catalog_lang, i.card_id,
            items.map((x) => ({ lang: x.catalog_lang, id: x.card_id, image: x.image })))}>
            <div class="tile-img">
              <CardImage src={i.image} alt={i.name} sub={i.number_label} />
              <span class="lang-flag"><Flag code={i.lang} /></span>
              {i.quantity > 1 && <span class="qty">×{i.quantity}</span>}
              {i.needs_review && <span class="flag-review">?</span>}
              <span class={`cond ${i.grading_company ? "graded" : ""}`}
                title={i.grading_company ? "Carta gradata" : CONDITIONS.find((c) => c.code === i.condition)?.label}>
                {i.grading_company ? `${i.grading_company} ${i.grade}` : i.condition}
              </span>
            </div>
            <span class="tile-name">{i.name}</span>
            <span class="tile-sub">
              {i.set_symbol && <img class="set-symbol" src={i.set_symbol} alt="" loading="lazy" decoding="async"
                onError={(e) => { (e.target as HTMLImageElement).style.display = "none"; }} />}
              <RarityMark value={i.rarity} />
              {CATALOG_BADGE[i.catalog_lang] && <span class="badge">{CATALOG_BADGE[i.catalog_lang]}</span>}
              {i.number_label ?? ""}
            </span>
            <span class="tile-price">{i.unit_price !== null ? price(i.total) : "—"}</span>
          </button>
        ))}
      </div>
    </>
  );
}

function ImportResult({ report, onClose }: { report: ImportReport; onClose: () => void }) {
  return (
    <div class="modal" onClick={onClose}>
      <div class="modal-card" onClick={(e) => e.stopPropagation()}>
        <h2>Import completato</h2>
        <p>In <b>{report.collection_name}</b>: {plural(report.cards, "carta", "carte")} ({plural(report.imported, "diversa", "diverse")}).
          I prezzi si aggiornano in qualche secondo.</p>
        {report.review.length > 0 && (
          <>
            <h3>Da verificare ({report.review.length})</h3>
            <p class="muted small">Il numero non corrispondeva: le ho abbinate per nome. Aprile e conferma.</p>
            <ul class="report-list">
              {report.review.map((r) => (
                <li><button class="link" onClick={() => { onClose(); openCard(r.catalog_lang, r.card_id); }}>
                  {r.file} → {r.matched}</button></li>
              ))}
            </ul>
          </>
        )}
        {report.unmatched.length > 0 && (
          <>
            <h3>Non importate ({report.unmatched.length})</h3>
            <ul class="report-list">
              {report.unmatched.map((u) => <li>{u.name} · {u.set} {u.number} ×{u.quantity}<br /><small class="muted">{u.reason}</small></li>)}
            </ul>
          </>
        )}
        <button class="btn primary" onClick={onClose}>Ok</button>
      </div>
    </div>
  );
}
