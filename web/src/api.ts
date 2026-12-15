// Chiamate al server PokeVault (stessa origine: il cookie di sessione viaggia da solo).

export class AuthError extends Error {}

export type CardSummary = {
  id: string;
  catalog_lang: string;
  name: string;
  number?: string;
  number_label?: string;
  set_id?: string;
  set_name?: string;
  set_logo?: string | null;
  image: string | null;
  owned?: number;
};

export type SetBrief = { id: string; name: string; logo: string | null; symbol: string | null; total: number | null;
  official: number | null; owned: number };
export type SeriesGroup = { id: string; name: string; logo: string | null; release_date: string | null; sets: SetBrief[] };
export type SetDetail = {
  id: string; catalog_lang: string; name: string; logo: string | null; symbol: string | null; serie: string | null;
  code: string; release_date: string | null; total: number; official: number | null; owned_unique: number;
  owned_cards: number; owned_value: number; cards: CardSummary[];
  /** Set del catalogo uniti in uno solo (es. 30th Celebration + Classic Collection): una sezione ciascuno. */
  sections?: { id: string; name: string; total: number }[];
};
export type Pokedex = { pokemon: [number, string, number, number][]; owned_species: number; total: number; pending: number };

export type Cardmarket = {
  currency: string;
  low: number | null;
  trend: number | null;
  avg: number | null;
  avg7: number | null;
  avg30: number | null;
  change_7d: number | null;
  change_30d: number | null;
  updated: string | null;
  id_product?: number | null;
};

export type PriceGroup = {
  langs: string[];
  label: string;
  card_id: string | null;
  catalog_lang: string | null;
  card_label: string | null;
  aggregated: boolean;
  estimated: boolean;
  cardmarket: Cardmarket | null;
  tcgplayer: { currency: string; market: number | null; low: number | null } | null;
  notes: string[];
};

export type TrackingInfo = {
  id: number;
  card_id: string;
  catalog_lang: string;
  variant: string;
  label: string;
  langs: string[];
  psa: boolean;
  image?: string | null;
  targets: { source: string; langs: string[]; baseline: number | null; currency: string }[];
};

export type CardDetail = {
  id: string;
  catalog_lang: string;
  name: string;
  label: string;
  image: string | null;
  image_small: string | null;
  image_from_other_lang?: boolean;
  number: string;
  rarity: string | null;
  illustrator: string | null;
  dex_ids: number[];
  category: string | null;
  stats: {
    hp: number | null;
    types: string[];
    stage: string | null;
    evolve_from: string | null;
    weaknesses: { type: string; value?: string }[];
    resistances: { type: string; value?: string }[];
    retreat: number | null;
    regulation_mark: string | null;
  };
  set: {
    id: string;
    name: string;
    code: string;
    logo: string | null;
    serie: string | null;
    release_date: string | null;
    official: number | null;
    total: number | null;
  };
  variants: { variant: string; label: string; groups: PriceGroup[] }[];
  marketplaces: { name: string; url: string }[];
  tracking: TrackingInfo[];
  owned: OwnedItem[];
  /** La tua foto (caricata o da URL): ha la precedenza sulle altre fonti. */
  custom_image?: string | null;
};

export type ItemDetails = {
  condition: string;
  grading_company: string | null;
  grade: string | null;
  purchase_price: number | null;
  purchase_date: string | null;
};

export type CollectionItem = ItemDetails & {
  id: number;
  collection_id: number;
  card_id: string;
  catalog_lang: string;
  name: string;
  set_id: string | null;
  set_name: string | null;
  number_label: string | null;
  image: string | null;
  rarity: string | null;
  variant: string;
  variant_label: string | null;
  lang: string;
  quantity: number;
  unit_price: number | null;
  total: number | null;
  needs_review: boolean;
  added_at: string | null;
  target_price?: number | null;
  set_symbol?: string | null;
  custom_image?: boolean;
};

export type OwnedItem = CollectionItem & { collection_name: string; kind?: string };

export type CollectionTotals = { value: number; cards: number; unique: number; unpriced: number };
export type CollectionSummary = CollectionTotals & { id: number; name: string; kind?: string; visibility?: string;
  show_values?: boolean };
export type CollectionDetail = CollectionSummary & {
  kind: string; visibility: string; show_values: boolean;
  /** Le carte di oggi ai prezzi di ogni giorno; l'ultimo punto è il valore attuale. Prima del primo prezzo noto
   *  di una carta vale quel prezzo: i giorni così sono "estimated". */
  history: { day: string; value: number; estimated?: boolean }[];
  history_estimated: number;
  history_estimated_until: string | null;
  items: CollectionItem[];
  pending_prices: number;
  /** Spesa e guadagno/perdita delle carte con un prezzo d'acquisto (null se nessuna ce l'ha). */
  purchase: { cards: number; spent: number; value: number; gain: number; gain_pct: number | null; unpriced: number } | null;
};

export type ImportReport = {
  collection_id: number;
  collection_name: string;
  imported: number;
  cards: number;
  review: { item_id: number; file: string; matched: string; card_id: string; catalog_lang: string }[];
  unmatched: { name: string; set: string; number: string; quantity: number; reason: string }[];
};

export type ChecklistPreview = {
  kind: "missing" | "owned";
  set_name: string;
  sets: { id: string; name: string }[];
  listed: number;
  listed_have: number;
  rest: number;
  rest_have: number;
  review: { line: string; card_id: string; name: string; set_name: string }[];
  unmatched: { line: string; reason: string }[];
  lang: string;
};

export type ChecklistResult = { collection_id: number; collection_name: string; wished: number; owned: number; skipped: number };

export type Graded = {
  available: boolean;
  reason?: string;
  source?: string;
  print?: string;
  tcgplayer_id?: string;
  usd_per_eur?: number | null;
  fx_date?: string | null;
  updated?: string | null;
  companies?: string[];
  grades?: {
    company: string;
    grade: string;
    price_usd: number | null;
    price_eur: number | null;
    median_usd: number | null;
    sales: number;
    trend: string | null;
  }[];
};

export type CtRange = "1G" | "1S" | "1M" | "6M" | "1A";
export type CtHistory = {
  available: boolean;
  reason?: string;
  langs?: string[];
  conditions?: string[];
  lang?: string;
  condition?: string;
  zero?: boolean;
  metric?: "median" | "low";
  range?: CtRange;
  points?: { t: string; value: number }[];
  daily?: boolean;
  current?: { value: number; at: string; offers: number } | null;
  change?: { abs: number; pct: number } | null;
  since?: string | null;
  complete?: boolean;
};

export type NewsItem = {
  kind: "price" | "wish";
  id: string;
  at: string;
  name: string;
  where: string;
  card_id: string;
  catalog_lang: string;
  variant: string;
  currency: string;
  tag?: string;
  langs?: string[];
  graded?: string | null;
  old?: number | null;
  new?: number | null;
  pct?: number | null;
  target?: number | null;
  delivery?: string;
  delivered?: boolean;
};

export type FriendCollection = { id: number; name: string; kind: string; cards: number; unique: number; value?: number };
export type Friend = { id: number; name: string; cards: number; unique: number; collections: FriendCollection[];
  they_have: number; you_have: number };
export type FriendItem = CollectionItem & { i_have?: boolean; i_want?: boolean };
export type TradeCard = { id: number; card_id: string; catalog_lang: string; name: string; set_name: string | null;
  number_label: string | null; image: string | null; variant: string; lang: string; quantity: number;
  unit_price: number | null; total: number | null; condition?: string; grading_company?: string | null;
  grade?: string | null };
export type Trade = {
  id: number; status: "proposed" | "accepted" | "rejected" | "cancelled" | "countered" | "completed" | "undone";
  role: "proposer" | "recipient"; other: { id: number; name: string }; message: string | null; parent_id: number | null;
  give: TradeCard[]; take: TradeCard[]; give_value: number; take_value: number; i_confirmed: boolean;
  they_confirmed: boolean; created_at: string; updated_at: string; can_undo: boolean; needs_me?: boolean;
};

export type DeviceSession = { id: number; user_agent: string | null; created_at: string; last_seen_at: string;
  current: boolean };
export type ScanResult = {
  found: boolean;
  usage?: { used: number; limit: number } | null;
  confident?: boolean;
  message: string | null;
  candidates: CardSummary[];
  read?: { name: string | null; set_code: string | null; number: string | null };
};

// --- copia locale delle risposte -------------------------------------------------------------------------------
// Ogni lettura (GET) riuscita resta in memoria e sul telefono: aprendo l'app o cambiando scheda si mostra subito
// l'ultima versione e intanto si aggiorna dal server. Le scritture svuotano solo la memoria degli elenchi toccati
// alla prossima lettura (che arriva subito dopo).
const STORE = "pv:cache:";
const MAX_SAVED = 60;
const memo = new Map<string, unknown>();
let order: string[] = [];
try { order = JSON.parse(localStorage.getItem(STORE + "#order") || "[]"); } catch { order = []; }

const SKIP = /^\/api\/(search|scan|login|logout|push|invites|sessions)/;

function remember(path: string, data: unknown) {
  memo.set(path, data);
  if (SKIP.test(path)) return;
  order = [path, ...order.filter((p) => p !== path)];
  try {
    for (const old of order.splice(MAX_SAVED)) localStorage.removeItem(STORE + old);
    localStorage.setItem(STORE + path, JSON.stringify(data));
    localStorage.setItem(STORE + "#order", JSON.stringify(order));
  } catch {
    forgetAll(false);  // spazio pieno: si ricomincia, resta solo la memoria
  }
}

function recall<T>(path: string): T | undefined {
  if (memo.has(path)) return memo.get(path) as T;
  try {
    const raw = localStorage.getItem(STORE + path);
    if (raw) {
      const data = JSON.parse(raw) as T;
      memo.set(path, data);
      return data;
    }
  } catch { /* copia illeggibile: si ignora */ }
  return undefined;
}

/** Cancella le copie salvate (cambio utente, uscita). */
export function forgetAll(clearMemory = true) {
  if (clearMemory) memo.clear();
  try {
    for (const k of Object.keys(localStorage)) if (k.startsWith(STORE)) localStorage.removeItem(k);
  } catch { /* niente */ }
  order = [];
}

/** C'è una sessione aperta su questo telefono? (per aprire l'app senza aspettare il server) */
export const session = {
  get known() { try { return localStorage.getItem("pv:session") === "1"; } catch { return false; } },
  set known(v: boolean) { try { if (v) localStorage.setItem("pv:session", "1"); else localStorage.removeItem("pv:session"); } catch { /* niente */ } },
};

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const resp = await fetch(path, { credentials: "same-origin", ...init });
  if (resp.status === 401) {
    session.known = false;
    throw new AuthError("login");
  }
  if (!resp.ok) {
    let message = `Errore ${resp.status}`;
    try {
      message = (await resp.json()).detail || message;
    } catch {
      /* risposta non JSON */
    }
    throw new Error(message);
  }
  const data = (await resp.json()) as T;
  if (!init.method || init.method === "GET") remember(path, data);
  return data;
}

/** Ultima risposta salvata per questa lettura, senza chiamare il server (undefined se non c'è). */
function peek<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (init.method && init.method !== "GET" ? undefined : recall<T>(path)) as unknown as Promise<T>;
}

const json = (body: unknown): RequestInit => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

type Req = <T>(path: string, init?: RequestInit) => Promise<T>;

const makeApi = (req: Req) => ({
  me: () => req<{ app: string; user_id: number; name: string; owner: boolean; photos: boolean; graded: boolean }>("/api/me"),
  rename: (name: string) => req<{ name: string }>("/api/me", { method: "PATCH", ...json({ name }) }),
  createInvite: () => req<{ code: string; path: string; expires_at: string }>("/api/invites", { method: "POST" }),
  inviteInfo: (code: string) => req<{ inviter: string }>(`/api/invites/${encodeURIComponent(code)}`),
  acceptInvite: (code: string, name: string, pin: string) =>
    req<{ ok: boolean; name: string }>(`/api/invites/${encodeURIComponent(code)}/accept`, { method: "POST", ...json({ name, pin }) }),
  friends: () => req<{ friends: Friend[] }>("/api/friends"),
  removeFriend: (id: number) => req<{ ok: boolean }>(`/api/friends/${id}`, { method: "DELETE" }),
  friendCollection: (fid: number, cid: number) =>
    req<{ id: number; name: string; kind: string; friend: string; show_values: boolean; value?: number; cards: number;
      unique: number; items: FriendItem[] }>(`/api/friends/${fid}/collections/${cid}`),
  matches: (fid: number) => req<{ friend: string; they_have: CollectionItem[]; you_have: CollectionItem[] }>(`/api/friends/${fid}/matches`),
  tradeable: (fid: number) => req<{ theirs: CollectionItem[]; mine: CollectionItem[] }>(`/api/friends/${fid}/tradeable`),
  privacy: (cid: number, body: { visibility?: string; show_values?: boolean }) =>
    req<{ visibility: string; show_values: boolean }>(`/api/collections/${cid}/privacy`, { method: "PATCH", ...json(body) }),
  trades: () => req<{ trades: Trade[]; pending: number }>("/api/trades"),
  propose: (body: { friend_id: number; give: { item_id: number; quantity: number }[];
    take: { item_id: number; quantity: number }[]; message?: string; parent_id?: number }) =>
    req<{ trade: Trade }>("/api/trades", { method: "POST", ...json(body) }),
  tradeAction: (id: number, action: string) => req<{ trade: Trade }>(`/api/trades/${id}/${action}`, { method: "POST" }),
  setTarget: (itemId: number, target: number | null) =>
    req<{ item: CollectionItem }>(`/api/collection-items/${itemId}/target`, { method: "PATCH", ...json({ target_price: target }) }),
  login: (pin: string) => req<{ ok: boolean }>("/api/login", { method: "POST", ...json({ pin }) }),
  logout: () => req<{ ok: boolean }>("/api/logout", { method: "POST" }),
  sessions: () => req<{ sessions: DeviceSession[] }>("/api/sessions"),
  closeSession: (id: number) => req<{ ok: boolean }>(`/api/sessions/${id}`, { method: "DELETE" }),
  logoutOthers: () => req<{ ok: boolean; closed: number }>("/api/sessions/logout-all?keep_current=true", { method: "POST" }),
  search: (q: string, lang: string) =>
    req<{ cards: CardSummary[] }>(`/api/search?q=${encodeURIComponent(q)}&lang=${lang}`),
  recent: () => req<{ cards: CardSummary[] }>("/api/recent"),
  card: (lang: string, id: string) =>
    req<CardDetail>(`/api/cards/${encodeURIComponent(lang)}/${encodeURIComponent(id)}`),
  graded: (lang: string, id: string, variant: string) =>
    req<Graded>(`/api/cards/${encodeURIComponent(lang)}/${encodeURIComponent(id)}/graded?variant=${variant}`),
  sets: (lang: string) => req<{ series: SeriesGroup[]; owned_sets: number }>(`/api/sets?lang=${lang}`),
  set: (lang: string, id: string) =>
    req<SetDetail>(`/api/sets/${encodeURIComponent(lang)}/${encodeURIComponent(id)}`),
  pokedex: () => req<Pokedex>("/api/pokedex"),
  priceHistory: (idProduct: number, near: number) =>
    req<{ points: { day: string; price: number }[] }>(`/api/price-history/${idProduct}?near=${near}`),
  scanUsage: () => req<{ usage: { used: number; limit: number } | null }>("/api/scan/usage"),
  pushKey: () => req<{ public_key: string }>("/api/push/key"),
  pushStatus: (endpoint: string) =>
    req<{ devices: number; this_device: boolean }>(`/api/push/status?endpoint=${encodeURIComponent(endpoint)}`),
  pushSubscribe: (sub: PushSubscriptionJSON) =>
    req<{ ok: boolean }>("/api/push/subscribe", { method: "POST", ...json(sub) }),
  pushUnsubscribe: (endpoint: string) =>
    req<{ ok: boolean }>("/api/push/unsubscribe", { method: "POST", ...json({ endpoint }) }),
  cardtrader: (idProduct: number, q: { lang: string; variant: string; condition: string; zero: boolean;
    metric: "median" | "low"; range: CtRange }) =>
    req<CtHistory>(`/api/cardtrader/${idProduct}?${new URLSearchParams({ ...q, zero: String(q.zero) })}`),
  news: () => req<{ days: number; items: NewsItem[] }>("/api/news"),
  pushTest: () => req<{ sent: number }>("/api/push/test", { method: "POST" }),
  scan: (image: Blob) =>
    req<ScanResult>("/api/scan", { method: "POST", headers: { "Content-Type": image.type }, body: image }),
  tracking: () => req<{ trackings: TrackingInfo[] }>("/api/tracking"),
  track: (body: { card_id: string; catalog_lang: string; variant: string; langs: string[]; psa: boolean }) =>
    req<{ tracking: TrackingInfo }>("/api/tracking", { method: "PUT", ...json(body) }),
  untrack: (id: number) => req<{ ok: boolean }>(`/api/tracking/${id}`, { method: "DELETE" }),
  collections: () => req<{ collections: CollectionSummary[] }>("/api/collections"),
  collection: (id: number) => req<CollectionDetail>(`/api/collections/${id}`),
  createCollection: (name: string) =>
    req<{ id: number; name: string }>("/api/collections", { method: "POST", ...json({ name }) }),
  renameCollection: (id: number, name: string) =>
    req<{ id: number; name: string }>(`/api/collections/${id}`, { method: "PATCH", ...json({ name }) }),
  deleteCollection: (id: number) => req<{ ok: boolean }>(`/api/collections/${id}`, { method: "DELETE" }),
  exportUrl: (id: number) => `/api/collections/${id}/export.csv`,
  refreshCollection: (id: number) => req<{ ok: boolean }>(`/api/collections/${id}/refresh`, { method: "POST" }),
  importCollection: (fileText: string) =>
    req<ImportReport>("/api/collections/import", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: fileText,
    }),
  checklistPreview: (text: string) =>
    req<ChecklistPreview>("/api/collections/checklist/preview", { method: "POST", ...json({ text }) }),
  checklistImport: (body: { text: string; wish: boolean; own: boolean; lang: string; collection_id?: number }) =>
    req<ChecklistResult>("/api/collections/checklist", { method: "POST", ...json(body) }),
  setItem: (body: { collection_id?: number; card_id: string; catalog_lang: string; variant: string; lang: string;
    quantity: number; wishlist?: boolean; condition?: string; grading_company?: string | null; grade?: string | null }) =>
    req<{ item: CollectionItem | null; owned: OwnedItem[] }>("/api/collection-items", { method: "PUT", ...json(body) }),
  confirmItem: (id: number) => req<{ ok: boolean }>(`/api/collection-items/${id}/confirm`, { method: "POST" }),
  deleteItem: (id: number) => req<{ ok: boolean }>(`/api/collection-items/${id}`, { method: "DELETE" }),
  /** copies < quantità: solo quelle copie prendono i nuovi dettagli, in una riga a parte. */
  setDetails: (id: number, body: ItemDetails & { copies?: number }) =>
    req<{ item: CollectionItem; owned: OwnedItem[] }>(`/api/collection-items/${id}/details`, { method: "PATCH", ...json(body) }),
  /** La tua foto per la carta: un file (già ridotto) oppure un URL https. */
  setCustomImage: (lang: string, id: string, photo: Blob | string) =>
    req<{ image: string }>(`/api/custom-images/${lang}/${encodeURIComponent(id)}`, typeof photo === "string"
      ? { method: "PUT", ...json({ url: photo }) }
      : { method: "PUT", headers: { "Content-Type": photo.type }, body: photo }),
  deleteCustomImage: (lang: string, id: string) =>
    req<{ ok: boolean }>(`/api/custom-images/${lang}/${encodeURIComponent(id)}`, { method: "DELETE" }),
});

export const api = makeApi(req);

type Api = typeof api;
/** Stesse letture di `api`, ma restituiscono subito la copia salvata (o undefined): `cached.sets("en")`. */
export const cached = makeApi(peek) as unknown as {
  [K in keyof Api]: (...args: Parameters<Api[K]>) => Awaited<ReturnType<Api[K]>> | undefined;
};

