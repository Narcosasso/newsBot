// Tema prima del primo disegno (stessa logica di src/theme.ts). Caricato senza defer da index.html.
(function () {
  var p = null;
  try { p = localStorage.getItem("pv-theme"); } catch (e) {}
  var dark = p === "dark" || (p !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  document.querySelector('meta[name="theme-color"]').setAttribute("content", dark ? "#14120f" : "#f4f1ea");
})();
