import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { api, AuthError, forgetAll, session } from "./api";
import { Lazy } from "./lazy";
import { LoginScreen } from "./screens/Login";
import { ScanScreen } from "./screens/Scan";
import { SearchScreen } from "./screens/Search";
import { PokedexScreen } from "./screens/Pokedex";
import { SetsScreen } from "./screens/Sets";
import { CollectionScreen } from "./screens/Collection";
import { go } from "./nav";
import { Icon } from "./ui";

// Schermate secondarie: un blocco a parte ciascuna, scaricato alla prima apertura.
const loadCardDetail = () => import("./screens/CardDetail").then((m) => m.CardDetailScreen);
const loadFriends = () => import("./screens/Friends").then((m) => m.FriendsScreen);
const loadInvite = () => import("./screens/Invite").then((m) => m.InviteScreen);
const loadNews = () => import("./screens/News").then((m) => m.NewsScreen);

export type Tab = "dex" | "sets" | "collection" | "friends" | "scan" | "search";

const TABS: { id: Tab; label: string; icon: string }[] = [
  { id: "dex", label: "Pokédex", icon: "dex" },
  { id: "sets", label: "Espansioni", icon: "grid" },
  { id: "collection", label: "Collezione", icon: "folder" },
  { id: "friends", label: "Amici", icon: "users" },
  { id: "scan", label: "Scansiona", icon: "scan" },
  { id: "search", label: "Cerca", icon: "search" },
];

/** Percorso dall'hash: "#/card/en/sv03.5-006" -> ["card", "en", "sv03.5-006"]. */
function useRoute(): string[] {
  const read = () => decodeURIComponent(location.hash.replace(/^#\/?/, "")).split("/").filter(Boolean);
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => setRoute(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

export function App() {
  const route = useRoute();
  // Se su questo telefono c'era già una sessione l'app si apre subito; il server conferma in sottofondo.
  const [state, setState] = useState<"loading" | "login" | "ready">(session.known ? "ready" : "loading");
  const signedIn = () => { forgetAll(); session.known = true; setState("ready"); };
  const [lastTab, setLastTab] = useState<Tab>("search");
  const [lastPath, setLastPath] = useState("search");  // chiudendo una carta si torna esattamente qui
  const [pending, setPending] = useState(0);           // scambi che aspettano una tua risposta
  useEffect(() => {
    if (state !== "ready") return;
    const poll = () => api.trades().then((r) => setPending(r.pending)).catch(() => {});
    poll();
    const t = setInterval(poll, 60000);
    window.addEventListener("hashchange", poll);
    return () => { clearInterval(t); window.removeEventListener("hashchange", poll); };
  }, [state]);

  const check = () =>
    api
      .me()
      .then(() => { session.known = true; setState("ready"); })
      .catch((e) => setState(e instanceof AuthError ? "login" : "ready"));

  useEffect(() => {
    check();
    // Qualsiasi chiamata che scopre la sessione scaduta riporta al PIN.
    const onAuth = (e: PromiseRejectionEvent) => {
      if (e.reason instanceof AuthError) setState("login");
    };
    window.addEventListener("unhandledrejection", onAuth);
    return () => window.removeEventListener("unhandledrejection", onAuth);
  }, []);

  const head = route[0] || "search";
  const isCard = head === "card" && route.length >= 3;
  const isNews = head === "novita";
  const isSheet = isCard || isNews;
  const tab: Tab = (TABS.find((t) => t.id === head)?.id ?? lastTab) as Tab;
  useEffect(() => {
    if (!isCard && TABS.some((t) => t.id === head)) {
      setLastTab(head as Tab);
      setLastPath(route.map(encodeURIComponent).join("/"));
    }
  }, [route.join("/"), isCard]);

  // Ogni scheda ricorda fin dove eri arrivato: cambiando scheda e tornando indietro riparti da lì.
  const scrolls = useRef<Record<string, number>>({});
  const shown = useRef(tab);
  useLayoutEffect(() => {
    if (shown.current === tab) return;
    scrolls.current[shown.current] = lastScroll.current;
    shown.current = tab;
    window.scrollTo(0, scrolls.current[tab] ?? 0);
  }, [tab]);
  const lastScroll = useRef(0);
  useEffect(() => {
    const on = () => { if (!isCardRef.current) lastScroll.current = window.scrollY; };
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, []);
  const isCardRef = useRef(isCard);
  isCardRef.current = isSheet;

  if (state === "loading") return <div class="splash"><Icon name="vault" size={64} /></div>;
  if (head === "invite" && route[1]) return <Lazy load={loadInvite} props={{ code: route[1], onDone: signedIn }} />;
  if (state === "login") return <LoginScreen onDone={signedIn} />;

  return (
    <div class="app">
      <main class="screen" hidden={isSheet}>
        {tab === "search" && <SearchScreen />}
        {tab === "scan" && <ScanScreen />}
        {tab === "collection" && <CollectionScreen />}
        {tab === "sets" && <SetsScreen route={head === "sets" ? route : ["sets"]} />}
        {tab === "dex" && <PokedexScreen />}
        {tab === "friends" && <Lazy load={loadFriends} props={{ route: head === "friends" ? route : ["friends"] }} />}
      </main>
      {isNews && <Lazy load={loadNews} props={{ onClose: () => go(lastPath) }} />}
      {isCard && <Lazy load={loadCardDetail} props={{ lang: route[1], id: route.slice(2).join("/"), onClose: () => go(lastPath) }} />}
      <nav class="tabbar" hidden={isSheet}>
        {TABS.map((t) => (
          <button class={`tab ${t.id === tab ? "active" : ""}`} onClick={() => go(t.id)} aria-label={t.label}>
            <Icon name={t.icon} size={22} />
            <span>{t.label}</span>
            {t.id === "friends" && pending > 0 && <span class="tab-badge">{pending}</span>}
          </button>
        ))}
      </nav>
    </div>
  );
}
