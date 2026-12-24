// Service worker di PokeVault: l'app si apre all'istante, anche se il server si sta ancora svegliando.
// - pagina e file /assets/ (hanno l'impronta nel nome), compresi i blocchi delle schermate caricate a richiesta
//   (citati dentro il JavaScript, non in index.html): dalla copia sul telefono; la pagina si aggiorna in
//   sottofondo a ogni apertura, quindi una nuova versione dell'app si vede dall'apertura successiva
// - /api e immagini esterne: mai in cache qui (le copie dei dati le gestisce l'app)
const CACHE = "pokevault-v6";
const ASSET = /\/assets\/[^"' )]+/g;
const CHUNK = /["']\.\/([\w.-]+\.js)["']/g;   // import("./CardDetail-ab12cd34.js")

/** Aggiunge ai file della pagina i blocchi JavaScript che quei file caricano a richiesta (anche a catena). */
async function withChunks(cache, pageAssets) {
  const all = [...pageAssets];
  for (let i = 0; i < all.length; i++) {
    if (!all[i].endsWith(".js")) continue;
    const hit = await cache.match(all[i]);
    if (!hit) continue;
    for (const m of (await hit.text()).matchAll(CHUNK)) {
      const path = "/assets/" + m[1];
      if (!all.includes(path)) all.push(path);
    }
  }
  return all;
}

/** Scarica la pagina, salva lei e i file che usa, e toglie i file delle versioni vecchie. */
async function refreshShell() {
  const resp = await fetch("/", { cache: "no-store" });
  if (!resp.ok) return resp;
  const html = await resp.clone().text();
  const cache = await caches.open(CACHE);
  const pageAssets = [...new Set(html.match(ASSET) || [])];
  const fetchMissing = (list) => Promise.all(list.map(async (a) => { if (!(await cache.match(a))) await cache.add(a); }));
  await fetchMissing(pageAssets);
  // Blocchi delle schermate a richiesta: restano disponibili offline e non vengono cancellati qui sotto.
  // Se uno non si scarica, l'app funziona lo stesso (lo chiederà alla rete quando serve).
  const assets = await withChunks(cache, pageAssets);
  await fetchMissing(assets.filter((a) => !pageAssets.includes(a))).catch(() => {});
  await cache.add("/theme-init.js").catch(() => {});   // tema anche offline (script esterno, non più inline)
  await cache.put("/", resp.clone());
  for (const req of await cache.keys()) {
    const path = new URL(req.url).pathname;
    if (path.startsWith("/assets/") && !assets.includes(path)) await cache.delete(req);
  }
  return resp;
}

self.addEventListener("install", (event) => {
  event.waitUntil(refreshShell().catch(() => {}).then(() =>
    caches.open(CACHE).then((c) => c.add("/manifest.webmanifest")).catch(() => {})));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))),
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) {
    return;
  }
  if (url.pathname.startsWith("/assets/") || url.pathname.startsWith("/icons/") || url.pathname === "/theme-init.js") {
    event.respondWith(
      caches.match(event.request).then(
        (hit) =>
          hit ||
          fetch(event.request).then((resp) => {
            if (resp.ok) {
              const copy = resp.clone();
              caches.open(CACHE).then((c) => c.put(event.request, copy));
            }
            return resp;
          }),
      ),
    );
    return;
  }
  if (event.request.mode === "navigate") {
    const fresh = refreshShell();
    event.respondWith(
      caches.match("/").then((hit) => {
        if (hit) {
          event.waitUntil(fresh.catch(() => {}));
          return hit;
        }
        return fresh.catch(() => caches.match("/"));
      }),
    );
  }
});

// Notifiche push (avvisi di prezzo, lista desideri): mostrate anche ad app chiusa.
self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { body: event.data ? event.data.text() : "" };
  }
  event.waitUntil(
    self.registration.showNotification(data.title || "PokeVault", {
      body: data.body || "",
      tag: data.tag || "pokevault",
      icon: "/icons/icon-192.png",
      badge: "/icons/icon-192.png",
      data: { url: data.url || "/#/collection" },
    }),
  );
});

// Tocco sulla notifica: apre (o riporta in primo piano) l'app sulla pagina giusta.
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/";
  // Link esterno (es. il run del deploy su GitHub): si apre a parte, l'app resta dov'è.
  if (new URL(url, self.location.origin).origin !== self.location.origin) {
    event.waitUntil(self.clients.openWindow(url));
    return;
  }
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
      for (const c of list) {
        if ("focus" in c) {
          c.navigate(url).catch(() => {});
          return c.focus();
        }
      }
      return self.clients.openWindow(url);
    }),
  );
});
