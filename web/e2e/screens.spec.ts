// Schermate principali in tema chiaro e scuro, su telefono e desktop (progetti di playwright.config.ts).
// Non è un confronto pixel per pixel: salva le immagini da guardare in docs/screenshots/.
//   SCREENSHOTS=1 npm run test:e2e -- e2e/screens.spec.ts      (oppure: npm run screenshots)
import { expect, type Page, test } from "@playwright/test";

const PIN = "482915";
const OUT = "../docs/screenshots";

test.skip(!process.env.SCREENSHOTS, "solo con SCREENSHOTS=1");

type Shot = { name: string; open: (page: Page) => Promise<void> };
const go = (hash: string, ready: string) => async (page: Page) => {
  await page.goto(`/${hash}`);
  await expect(page.locator(ready).first()).toBeVisible();
};

// Riga dell'amico, non dello scambio "Da Marco": amici e scambi arrivano da due richieste separate e, se gli scambi
// rispondono prima, l'unica riga con "Marco" a schermo è quella dello scambio (si apriva il foglio, non il profilo).
const openMarco = async (page: Page) => {
  await go("#/friends", ".list-row")(page);
  await page.locator(".list-row:has(.avatar)", { hasText: "Marco" }).click();
  await expect(page.locator(".friend-title")).toContainText("Marco");
};

const SHOTS: Shot[] = [
  { name: "collezione", open: go("#/collection", ".grid .tile") },
  { name: "collezione-carte", open: async (page) => {
    await go("#/collection", ".grid .tile")(page);
    await page.locator(".grid").scrollIntoViewIfNeeded();
    await page.evaluate(() => window.scrollBy(0, -60));
  } },
  { name: "carta", open: go("#/card/en/sv03.5-199", ".panel h2") },
  { name: "carta-prezzi", open: async (page) => {
    await go("#/card/en/sv03.5-199", ".panel h2")(page);
    await page.locator(".price-trend").first().scrollIntoViewIfNeeded();
  } },
  { name: "carta-copie", open: async (page) => {
    await go("#/card/en/sv03.5-199", ".panel h2")(page);
    await page.locator(".owned-row, .panel:has(.owned-row)").first().scrollIntoViewIfNeeded();
  } },
  { name: "ricerca", open: async (page) => {
    await go("#/search", ".searchbar input")(page);
    await page.locator(".searchbar input").fill("Charizard ex");
    await expect(page.locator(".grid .tile, .list-row").first()).toBeVisible();
  } },
  { name: "novita", open: go("#/novita", ".news-row") },
  { name: "espansioni", open: go("#/sets", ".screen-head h1") },
  { name: "set-30th", open: async (page) => {
    await go("#/sets/en/30th", ".set-hero h1")(page);
    await page.getByRole("heading", { name: /^Classic Collection/ }).scrollIntoViewIfNeeded();
  } },
  { name: "pokedex", open: go("#/dex", ".screen-head h1") },
  { name: "amici", open: go("#/friends", ".list-row") },
  { name: "scambio", open: async (page) => {
    await go("#/friends", ".list-row")(page);
    await page.locator(".list .list-row").first().click();
    await expect(page.locator(".modal-card")).toBeVisible();
  } },
  { name: "amico", open: async (page) => {
    await openMarco(page);
    await expect(page.locator("h2.section").first()).toBeVisible();
  } },
  { name: "amico-carte", open: async (page) => {
    await openMarco(page);
    await page.getByRole("button", { name: /Le mie carte|Carte/ }).first().click();
    await expect(page.locator(".tile").first()).toBeVisible();
  } },
  { name: "seguite", open: async (page) => {
    await go("#/collection", ".grid .tile")(page);
    await page.getByRole("button", { name: "Seguite" }).click();
    await page.waitForTimeout(300);
  } },
  { name: "impostazioni", open: async (page) => {
    await go("#/collection", ".grid .tile")(page);
    await page.getByRole("button", { name: "Impostazioni" }).click();
    await expect(page.locator(".modal-card h2")).toHaveText("Impostazioni");
  } },
  { name: "menu", open: async (page) => {
    await go("#/collection", ".grid .tile")(page);
    await page.getByRole("button", { name: "Altre azioni" }).click();
    await expect(page.locator(".action-list")).toBeVisible();
  } },
];

for (const theme of ["light", "dark"] as const) {
  test.describe(theme === "light" ? "tema chiaro" : "tema scuro", () => {
    test.beforeEach(async ({ page, baseURL }) => {
      await page.addInitScript((t) => localStorage.setItem("pv-theme", t), theme);
      await page.route("**/*", (route) => {
        const url = route.request().url();
        return url.startsWith(baseURL!) || route.request().resourceType() === "image" ? route.continue() : route.abort();
      });
    });

    test("login", async ({ page }, info) => {
      await page.goto("/");
      await expect(page.locator(".pin")).toBeVisible();
      await page.screenshot({ path: `${OUT}/${theme}-${info.project.name}-login.jpg`, quality: 80 });
    });

    for (const shot of SHOTS) {
      test(shot.name, async ({ page }, info) => {
        expect((await page.request.post("/api/login", { data: { pin: PIN } })).ok()).toBeTruthy();
        await shot.open(page);
        await page.waitForLoadState("networkidle");
        await page.waitForTimeout(400);   // fine delle animazioni di apertura
        expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe(theme);
        await page.screenshot({ path: `${OUT}/${theme}-${info.project.name}-${shot.name}.jpg`, quality: 80 });
      });
    }
  });
}
