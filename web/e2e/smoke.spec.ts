// Test smoke: login, collezione, pagina carta, ricerca, export. Girano su telefono e desktop (playwright.config.ts).
// Dati: tests/e2e_server.py (4 carte, una senza foto, una senza prezzo, una con nome accentato).
import { readFileSync } from "node:fs";
import { expect, type Page, test as base } from "@playwright/test";

const PIN = "482915";
// 1×1 trasparente: le foto delle carte stanno su altri domini e i test non escono dalla macchina.
const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=", "base64");

// Ogni test finisce senza errori JS, senza errori in console e senza risposte HTTP ≥ 400,
// tranne quelle che dichiara con expected.push(/.../) (es. il 401 del PIN sbagliato).
const test = base.extend<{ expected: RegExp[] }>({
  expected: [async ({ page, baseURL }, use) => {
    const problems: string[] = [];
    const expected: RegExp[] = [];
    await page.route("**/*", (route) => {
      const url = route.request().url();
      if (url.startsWith(baseURL!)) return route.continue();
      if (route.request().resourceType() === "image") return route.fulfill({ contentType: "image/png", body: PIXEL });
      return route.abort();
    });
    page.on("pageerror", (e) => problems.push(`errore JS: ${e.message}`));
    page.on("console", (m) => {
      // Le risorse non caricate le controlla già "response", con l'indirizzo.
      if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) problems.push(`console: ${m.text()}`);
    });
    page.on("response", (r) => {
      if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url().replace(baseURL!, "")}`);
    });
    await use(expected);
    expect(problems.filter((p) => !expected.some((e) => e.test(p))), "errori nella pagina").toEqual([]);
  }, { auto: true }],
});

async function signIn(page: Page) {
  const r = await page.request.post("/api/login", { data: { pin: PIN } });
  expect(r.ok()).toBeTruthy();
}

async function noSideScroll(page: Page) {
  const [scroll, width] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
  expect(scroll, "scroll orizzontale").toBeLessThanOrEqual(width + 1);
}

test("login: PIN sbagliato poi giusto", async ({ page, expected }) => {
  expected.push(/^HTTP 401 GET \/api\/me$/, /^HTTP 401 POST \/api\/login$/); // non ancora entrato, poi PIN sbagliato
  await page.goto("/");
  await page.locator(".pin").fill("000000");
  await page.getByRole("button", { name: "Entra" }).click();
  await expect(page.locator(".login .error")).toBeVisible();
  await page.locator(".pin").fill(PIN);
  await page.getByRole("button", { name: "Entra" }).click();
  await expect(page.locator("nav.tabbar")).toBeVisible();
});

test("collezione: valore, grafico, carte", async ({ page, isMobile }) => {
  await signIn(page);
  await page.goto("/#/collection");
  await expect(page.locator(".value-main")).toContainText("325,34");
  // Grafico: chiuso di default sul telefono, aperto su desktop.
  const toggle = page.getByRole("button", { name: /il grafico$/ });
  await expect(toggle).toHaveAttribute("aria-expanded", isMobile ? "false" : "true");
  if (isMobile) {
    // Prime carte senza scorrere: almeno metà della foto sopra la barra delle schede.
    const tile = await page.locator(".grid .tile .card-img").first().boundingBox();
    const bar = await page.locator("nav.tabbar").boundingBox();
    expect(tile!.y + tile!.height / 2, "metà della prima foto sopra la barra").toBeLessThan(bar!.y);
    await toggle.click();
  }
  await expect(page.locator(".pchart")).toBeVisible();
  // Palkia non ha storico: conta al primo prezzo noto e il grafico lo dice.
  await expect(page.locator(".value-note").first()).toContainText(/1 carta con prezzo stimato prima del \d\d\/\d\d/);
  await expect(page.locator(".grid .tile")).toHaveCount(4);
  await expect(page.locator(".grid .tile", { hasText: "Flabébé" })).toContainText("—");
  await expect(page.locator(".grid .tile", { hasText: "Palkia" })).toContainText("022/30");
  // Etichette: gradazione o condizione, bandiera; spesa e guadagno delle carte con il prezzo d'acquisto.
  await expect(page.locator(".grid .tile", { hasText: "199/165" }).locator(".cond")).toHaveText("PSA 10");
  await expect(page.locator(".grid .tile", { hasText: "006/165" }).locator(".cond")).toHaveText("EX");
  await expect(page.locator(".value-gain")).toContainText("Spesa 254,00");
  await expect(page.locator(".value-gain .up")).toContainText("+58,81");
  await noSideScroll(page);
});

test("pagina carta: prezzi e numero; carta inesistente", async ({ page, expected }) => {
  expected.push(/^HTTP 404 GET \/api\/cards\/en\/nope-999/);
  await signIn(page);
  await page.goto("/#/card/en/sv03.5-199");
  await expect(page.locator("h1.sheet-title")).toHaveText("Charizard ex");
  await expect(page.locator(".panel h2", { hasText: "Prezzi" })).toBeVisible();
  await expect(page.locator(".card-meta")).toContainText("199/165");
  await expect(page.locator(".owned-tags")).toContainText("PSA 10");
  await expect(page.getByRole("button", { name: "Usa una tua foto" })).toBeVisible();
  await noSideScroll(page);

  // Andamento CardTrader: mediana Zero, lingua della mia copia (italiano), Near Mint, periodo 1M.
  const ct = page.locator(".ct-panel");
  await expect(ct.locator("h2")).toHaveText("Andamento su CardTrader");
  await expect(ct.locator(".ct-now b")).toHaveText(/306,50/);
  await expect(ct).toContainText("Mediana delle offerte CardTrader Zero · Italiano · Near Mint");
  await expect(ct.locator(".ct-since")).toContainText("Storico disponibile dal");
  await ct.getByRole("radio", { name: "1G" }).click();
  await expect(ct.locator(".ct-since")).toHaveCount(0);
  await expect(ct.locator(".ct-change")).toContainText("+");
  await ct.getByRole("radio", { name: "Non Zero" }).click();
  await expect(ct.locator(".ct-now b")).toHaveText(/286,50/);
  await ct.getByRole("radio", { name: "Minimo" }).click();
  await expect(ct.locator(".ct-now b")).toHaveText(/261,00/);
  await noSideScroll(page);

  await page.goto("/#/card/en/nope-999");
  await expect(page.getByRole("button", { name: "Cerca una carta" })).toBeVisible();
});

test("ricerca: per nome e per numero/totale", async ({ page }) => {
  await signIn(page);
  await page.goto("/#/search");
  const box = page.locator(".searchbar input");
  await box.fill("Charizard ex");
  await expect(page.getByText("Charizard ex").first()).toBeVisible();
  await box.fill("199/165");
  await expect(page.getByText("199/165").first()).toBeVisible();
  await noSideScroll(page);
});

test("espansioni: 30th Celebration è un set solo, con la Classic Collection come sezione", async ({ page, expected }) => {
  // la pagina carta precarica le vicine, che nel catalogo finto non ci sono
  expected.push(/^HTTP 404 GET \/api\/cards\/en\/30th-/);
  await signIn(page);
  await page.goto("/#/sets");
  const row = page.locator(".set-item", { hasText: "30th Celebration" });
  await expect(row).toContainText("191 carte");
  await expect(page.getByText("30th Classic Collection")).toHaveCount(0);
  await row.click();
  await expect(page.getByRole("heading", { name: /^Classic Collection/ })).toContainText("1/30");
  await expect(page.locator(".set-section")).toHaveCount(2);
  await expect(page.locator(".set-hero")).toContainText("1/191");
  await noSideScroll(page);
  // Le frecce della pagina carta scorrono tutte le sezioni in fila: 161 carte del set, poi le 30 della Classic.
  await page.locator(".set-section").nth(1).locator(".tile", { hasText: "Palkia" }).click();
  await expect(page.locator(".card-pos")).toHaveText("183 di 191");
  await page.getByRole("button", { name: "Chiudi" }).click();
  await page.locator(".set-section").first().locator(".tile", { hasText: "090/" }).click();
  await expect(page.locator(".card-pos")).toHaveText("90 di 191");
});

test("pagina carta: frecce, tasti e swipe nell'ordine della lista da cui è aperta", async ({ page, isMobile }) => {
  await signIn(page);
  await page.goto("/#/collection");
  const tiles = page.locator(".grid .tile");
  await expect(tiles.first()).toBeVisible();
  const names = await page.locator(".grid .tile .tile-name").allTextContents();
  const unique = [...new Set(names)];
  await tiles.first().click();
  const title = page.locator(".sheet-title");
  await expect(title).toHaveText(names[0]);
  await expect(page.locator(".card-pos")).toContainText(`1 di`);
  await expect(page.getByRole("button", { name: "Carta precedente" })).toBeDisabled();
  await page.getByRole("button", { name: "Carta successiva" }).click();
  await expect(title).toHaveText(unique[1] === names[0] ? unique[2] : names[1]);
  await expect(page.locator(".card-pos")).toContainText("2 di");
  if (isMobile) {   // swipe verso destra: torna alla precedente
    const box = (await page.locator(".hero").boundingBox())!;
    const y = box.y + box.height / 2;
    await page.locator(".sheet-body").dispatchEvent("touchstart", { touches: [{ identifier: 1, clientX: 60, clientY: y }] });
    await page.locator(".sheet-body").dispatchEvent("touchend", { changedTouches: [{ identifier: 1, clientX: 260, clientY: y + 5 }] });
  } else {
    await page.keyboard.press("ArrowLeft");
  }
  await expect(page.locator(".card-pos")).toContainText("1 di");
  await expect(title).toHaveText(names[0]);
  // "Chiudi" torna alla collezione, non alla carta di prima
  await page.getByRole("button", { name: "Chiudi" }).click();
  await expect(page).toHaveURL(/#\/collection/);
});

test("export CSV dalla collezione", async ({ page }) => {
  await signIn(page);
  await page.goto("/#/collection");
  await page.getByRole("button", { name: "Altre azioni" }).click();
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByText("Esporta in CSV").click()]);
  expect(download.suggestedFilename()).toMatch(/^pokevault-.*\.csv$/);
  const text = readFileSync((await download.path())!, "utf-8");
  expect(text.charCodeAt(0)).toBe(0xfeff); // BOM: Excel legge gli accenti
  const [header, ...rows] = text.slice(1).trim().split("\r\n");
  expect(header.startsWith("Nome;Espansione;")).toBeTruthy();
  expect(rows).toHaveLength(4);
  expect(text).toContain("Flabébé");
});

test("tema: chiaro, scuro, automatico dalle impostazioni", async ({ page }) => {
  await signIn(page);
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/#/collection");
  const theme = () => page.evaluate(() => document.documentElement.dataset.theme);
  expect(await theme()).toBe("light");
  await page.getByRole("button", { name: "Impostazioni" }).click();
  await page.getByRole("radio", { name: "Scuro" }).click();
  expect(await theme()).toBe("dark");
  await page.reload();                                   // la scelta resta
  expect(await theme()).toBe("dark");
  await page.getByRole("button", { name: "Impostazioni" }).click();
  await page.getByRole("radio", { name: "Automatico" }).click();
  expect(await theme()).toBe("light");
  await page.emulateMedia({ colorScheme: "dark" });      // automatico segue il sistema
  await expect.poll(theme).toBe("dark");
});

test("grafico del valore: la scelta di aprirlo o chiuderlo resta", async ({ page }) => {
  await signIn(page);
  await page.goto("/#/collection");
  const toggle = page.getByRole("button", { name: /il grafico$/ });
  const before = await toggle.getAttribute("aria-expanded");
  await toggle.click();
  const after = before === "true" ? "false" : "true";
  await expect(toggle).toHaveAttribute("aria-expanded", after);
  await expect(page.locator(".value-card .pchart")).toHaveCount(after === "true" ? 1 : 0);
  await page.reload();
  await expect(page.getByRole("button", { name: /il grafico$/ })).toHaveAttribute("aria-expanded", after);
});

test("notifiche: pulsante per inviare una notifica di prova", async ({ page }) => {
  // Il browser dei test non ha un servizio push: si simula un telefono con le notifiche già attive.
  await page.addInitScript(() => {
    Object.defineProperty(Notification, "permission", { get: () => "granted" });
    Object.defineProperty(navigator, "standalone", { get: () => true });  // iPhone: app sulla schermata Home
    const sub = { endpoint: "https://push.example/telefono", toJSON: () => ({ endpoint: "https://push.example/telefono" }) };
    Object.defineProperty(ServiceWorkerContainer.prototype, "ready", {
      get: () => Promise.resolve({ pushManager: { getSubscription: async () => sub } }),
    });
  });
  let tests = 0;
  await signIn(page);
  await page.route("**/api/push/status?**", (r) => r.fulfill({ json: { devices: 1, this_device: true } }));
  await page.route("**/api/push/test", (r) => { tests++; return r.fulfill({ json: { sent: 1 } }); });
  await page.goto("/#/collection");
  await page.getByRole("button", { name: "Impostazioni" }).click();
  await expect(page.getByText("Attive su questo telefono")).toBeVisible();
  await expect(page.getByText(/arrivano solo come notifica dell'app/)).toBeVisible();
  await page.getByRole("button", { name: "Invia notifica di prova" }).click();
  await expect(page.getByText(/Inviata: dovrebbe arrivare tra qualche secondo/)).toBeVisible();
  expect(tests).toBe(1);
});

test("novità: avvisi di prezzo e lista desideri, anche se la notifica non è arrivata", async ({ page }) => {
  await signIn(page);
  await page.goto("/#/collection");
  const bell = page.getByRole("button", { name: /^Novità/ });
  await expect(bell).toHaveAccessibleName("Novità (ce ne sono di nuove)");
  await bell.click();
  await expect(page).toHaveURL(/#\/novita$/);
  await expect(page.getByRole("heading", { name: "Novità" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Oggi" })).toBeVisible();
  await expect(page.getByText(/notifica non arrivata/)).toBeVisible();
  await expect(page.getByText("−20,0%").or(page.getByText("-20,0%")).first()).toBeVisible();
  await expect(page.getByText("Pikachu")).toBeVisible();
  await expect(page.getByText("Bulbasaur")).toHaveCount(0);    // oltre i 60 giorni
  await noSideScroll(page);
  await page.getByRole("button", { name: "Chiudi" }).click();
  await expect(page).toHaveURL(/#\/collection$/);
  await expect(page.getByRole("button", { name: "Novità", exact: true })).toBeVisible();  // pallino spento
});

test("schermate secondarie: il blocco arriva solo quando serve (dettaglio carta e Amici)", async ({ page }) => {
  const chunks: string[] = [];
  page.on("request", (r) => {
    const m = new URL(r.url()).pathname.match(/\/assets\/(CardDetail|Friends|News|Invite)-[^/]+\.js$/);
    if (m) chunks.push(m[1]);
  });
  await signIn(page);
  await page.goto("/#/collection");
  await expect(page.locator(".grid .tile").first()).toBeVisible();
  expect(chunks, "all'apertura non si scaricano le schermate secondarie").toEqual([]);

  await page.locator(".grid .tile").first().click();
  await expect(page.locator("h1.sheet-title")).toBeVisible();
  expect(chunks).toContain("CardDetail");
  await page.getByRole("button", { name: "Chiudi" }).click();

  await page.getByRole("button", { name: "Amici" }).click();
  await expect(page).toHaveURL(/#\/friends$/);
  await expect(page.locator(".list-row").first()).toBeVisible();
  expect(chunks).toContain("Friends");
});

test("schermate secondarie: se il blocco non arriva c'è «Riprova»", async ({ page }) => {
  await signIn(page);
  let blocked = true;
  await page.route(/\/assets\/CardDetail-[^/]+\.js$/, (route) => (blocked ? route.abort() : route.continue()));
  await page.goto("/#/card/en/sv03.5-199");
  await expect(page.getByRole("button", { name: "Riprova" })).toBeVisible();
  blocked = false;
  await page.getByRole("button", { name: "Riprova" }).click();
  await expect(page.locator("h1.sheet-title")).toHaveText("Charizard ex");
});
