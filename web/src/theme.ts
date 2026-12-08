// Tema: chiaro, scuro o automatico (segue il sistema). La scelta resta su questo dispositivo.
// index.html applica lo stesso calcolo prima del primo disegno, così non si vede un lampo del tema sbagliato.
export type ThemePref = "auto" | "light" | "dark";

const KEY = "pv-theme";
const COLORS = { light: "#f4f1ea", dark: "#14120f" };  // barra di stato del telefono (meta theme-color)
const media = window.matchMedia("(prefers-color-scheme: dark)");

export function themePref(): ThemePref {
  try {
    const v = localStorage.getItem(KEY);
    if (v === "light" || v === "dark") return v;
  } catch { /* archiviazione non disponibile: automatico */ }
  return "auto";
}

export function applyTheme(pref: ThemePref = themePref()): void {
  const theme = pref === "dark" || (pref === "auto" && media.matches) ? "dark" : "light";
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", COLORS[theme]);
}

export function setThemePref(pref: ThemePref): void {
  try {
    if (pref === "auto") localStorage.removeItem(KEY); else localStorage.setItem(KEY, pref);
  } catch { /* vale solo fino alla chiusura */ }
  applyTheme(pref);
}

media.addEventListener("change", () => applyTheme());
