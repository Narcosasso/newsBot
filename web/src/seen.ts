// Novità già viste: modulo a parte, perché lo usano la Collezione (blocco iniziale)
// e la schermata Novità (caricata a richiesta).
const SEEN_KEY = "pv:news-seen";
export const NEWS_SEEN = "pv:news-seen";

/** Ultima volta che ho aperto Novità (per il pallino sulla campanella). */
export function newsSeenAt(): string {
  try { return localStorage.getItem(SEEN_KEY) ?? ""; } catch { return ""; }
}
export function markSeen() {
  try { localStorage.setItem(SEEN_KEY, new Date().toISOString()); } catch { /* niente memoria locale: pazienza */ }
  window.dispatchEvent(new Event(NEWS_SEEN));
}
