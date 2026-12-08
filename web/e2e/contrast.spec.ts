// Contrasto WCAG AA (≥ 4,5:1) del testo che conta, misurato sui colori veri della pagina in tema chiaro e scuro:
// prezzi, variazioni verdi e rosse, etichette sulle foto, testo secondario.
import { expect, type Page, test } from "@playwright/test";

const PIN = "482915";

/** Rapporto di contrasto tra il colore del testo e il fondo effettivo (strati semitrasparenti compresi). */
async function contrasts(page: Page, selectors: string[]) {
  return page.evaluate((sels) => {
    const parse = (c: string): number[] => {
      const m = c.match(/rgba?\(([^)]+)\)/);
      if (m) { const v = m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return [v[0], v[1], v[2], v[3] ?? 1]; }
      const s = c.match(/color\(srgb ([^)]+)\)/);   // color-mix(...) calcolato
      if (s) { const v = s[1].split(/[ /]+/).filter(Boolean).map(Number); return [v[0] * 255, v[1] * 255, v[2] * 255, v[3] ?? 1]; }
      return [0, 0, 0, 0];
    };
    const over = (top: number[], under: number[]) => [0, 1, 2].map((i) => top[i] * top[3] + under[i] * (1 - top[3])).concat(1);
    const background = (el: Element | null): number[] => {
      const layers: number[][] = [];
      for (let e = el; e; e = e.parentElement) {
        const bg = parse(getComputedStyle(e).backgroundColor);
        if (bg[3] > 0) { layers.push(bg); if (bg[3] >= 1) break; }
      }
      return layers.reverse().reduce((acc, l) => over(l, acc), [255, 255, 255, 1]);
    };
    const lum = (c: number[]) => {
      const f = (v: number) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
      return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]);
    };
    const out: Record<string, number> = {};
    for (const sel of sels) {
      const el = document.querySelector(sel);
      if (!el) { out[sel] = -1; continue; }
      const bg = background(el);
      const fg = over(parse(getComputedStyle(el).color), bg);
      const [a, b] = [lum(fg), lum(bg)].sort((x, y) => y - x);
      out[sel] = Math.round(((a + 0.05) / (b + 0.05)) * 100) / 100;
    }
    return out;
  }, selectors);
}

for (const theme of ["light", "dark"] as const) {
  test(`contrasto AA, tema ${theme === "light" ? "chiaro" : "scuro"}`, async ({ page }) => {
    await page.addInitScript((t) => localStorage.setItem("pv-theme", t), theme);
    await page.route("**/*", (r) => r.request().url().startsWith("http://127.0.0.1") ? r.continue() : r.abort());
    expect((await page.request.post("/api/login", { data: { pin: PIN } })).ok()).toBeTruthy();

    await page.addInitScript(() => localStorage.setItem("pv-value-chart", "open"));   // note del grafico comprese
    await page.goto("/#/collection");
    await expect(page.locator(".grid .tile")).toHaveCount(4);
    const collection = await contrasts(page, [
      ".value-main", ".value-label", ".value-line .trend.up", ".value-gain", ".value-gain .up", ".value-note",
      ".tile-name", ".tile-sub", ".tile-price", ".tile-img .cond:not(.graded)", ".tile-img .cond.graded", ".tile-img .qty",
      ".chip.on", ".chip:not(.on)", ".sort-dir", ".tab.active", ".tab:not(.active)",
    ]);

    await page.goto("/#/card/en/sv03.5-199");
    await expect(page.locator(".panel h2").first()).toBeVisible();
    const card = await contrasts(page, [
      ".price-main", ".price-head", ".price-caption", ".price-grid small", ".trend.down", ".trend small",
      ".set-line", ".pill.gold", ".owned-tags .tag.gold", ".owned-tags .tag.up", ".info-text small",
    ]);
    const all = { ...collection, ...card };
    const weak = Object.entries(all).filter(([, r]) => r !== -1 && r < 4.5);
    expect(weak, `sotto 4,5:1 (${JSON.stringify(all)})`).toEqual([]);
  });
}
