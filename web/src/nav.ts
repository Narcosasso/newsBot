// Navigazione con l'hash dell'indirizzo (#/search, #/card/en/sv03.5-006): funziona anche offline e nella Home.

export function go(path: string) {
  location.hash = `#/${path}`;
}

const cardPath = (lang: string, id: string) => `card/${encodeURIComponent(lang)}/${encodeURIComponent(id)}`;

/** Una carta di una lista (collezione, set, ricerca, desideri…), nell'ordine in cui è mostrata. */
export type CardRef = { lang: string; id: string; image?: string | null };

// Lista da cui si è aperta la carta: le frecce della pagina carta passano alla precedente e alla successiva.
let browse: CardRef[] = [];
let browsePos = -1;

/** Apre la pagina di una carta. Con `list` (la lista così com'è sullo schermo, già filtrata e ordinata) la pagina
 *  ha le frecce per scorrerla; senza, la carta è aperta da sola (novità, scansione…) e le frecce non ci sono. */
export function openCard(lang: string, id: string, list?: CardRef[]) {
  const seen = new Set<string>();
  // La stessa carta può comparire più volte (una riga per copia): nelle frecce conta una volta sola.
  browse = (list ?? []).filter((c) => {
    const key = `${c.lang}:${c.id}`;
    return seen.has(key) ? false : (seen.add(key), true);
  });
  browsePos = browse.findIndex((c) => c.lang === lang && c.id === id);
  if (browsePos < 0) browse = [];
  go(cardPath(lang, id));
}

/** Precedente e successiva della carta aperta nella lista da cui viene, e la sua posizione. */
export function cardNeighbours(lang: string, id: string): { prev?: CardRef; next?: CardRef; pos: number; total: number } {
  const at = browse[browsePos];
  const pos = at && at.lang === lang && at.id === id ? browsePos : browse.findIndex((c) => c.lang === lang && c.id === id);
  if (pos < 0) return { pos: -1, total: 0 };
  browsePos = pos;
  return { prev: browse[pos - 1], next: browse[pos + 1], pos, total: browse.length };
}

/** Passa a un'altra carta della stessa lista senza allungare la cronologia: "Chiudi" e "Indietro" tornano alla lista. */
export function stepCard(to: CardRef) {
  const pos = browse.findIndex((c) => c.lang === to.lang && c.id === to.id);
  if (pos >= 0) browsePos = pos;
  location.replace(`#/${cardPath(to.lang, to.id)}`);
}

/** Una carta posseduta è cambiata (quantità, dettagli, foto) da una scheda aperta sopra la collezione:
 *  la collezione sotto si ricarica. */
export const COLLECTION_CHANGED = "pv:collection-changed";
export function collectionChanged() {
  window.dispatchEvent(new Event(COLLECTION_CHANGED));
}
