import type { ComponentType } from "preact";
import { useEffect, useState } from "preact/hooks";
import { Spinner } from "./ui";

/** Schermata caricata a richiesta con import(): attesa semplice mentre il blocco arriva, «Riprova» se non arriva
 *  (offline, blocco di una versione vecchia). Senza preact/compat: pochi byte. */
export function Lazy<P extends object>({ load, props }: { load: () => Promise<ComponentType<P>>; props: P }) {
  const [view, setView] = useState<{ C: ComponentType<P> } | "error" | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    setView(null);
    load().then((C) => alive && setView({ C }), () => alive && setView("error"));
    return () => { alive = false; };
  }, [attempt]);
  if (view === null) return <div class="lazy-wait"><Spinner label="Carico…" /></div>;
  if (view === "error") {
    return (
      <div class="empty">
        <h2>Non riesco a caricare la schermata</h2>
        <p>Controlla la connessione e riprova.</p>
        <button class="btn" onClick={() => setAttempt(attempt + 1)}>Riprova</button>
      </div>
    );
  }
  const C = view.C;
  return <C {...props} />;
}
