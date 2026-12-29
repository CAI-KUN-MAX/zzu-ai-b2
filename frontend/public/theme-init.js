(function () {
  var mode;
  try { mode = localStorage.getItem("offer.theme"); } catch (e) {}
  document.documentElement.dataset.theme = mode === "dark" || mode === "light"
    ? mode
    : (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
})();
