// Navigazione con l'hash dell'indirizzo (#/search, #/card/en/sv03.5-006): funziona anche offline e nella Home.

export function go(path: string) {
  location.hash = `#/${path}`;
}

export function openCard(lang: string, id: string) {
  go(`card/${encodeURIComponent(lang)}/${encodeURIComponent(id)}`);
}

/** Una carta posseduta è cambiata (quantità, dettagli, foto) da una scheda aperta sopra la collezione:
 *  la collezione sotto si ricarica. */
export const COLLECTION_CHANGED = "pv:collection-changed";
export function collectionChanged() {
  window.dispatchEvent(new Event(COLLECTION_CHANGED));
}
