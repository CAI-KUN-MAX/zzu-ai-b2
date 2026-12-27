import { useEffect, useState } from "react";

export type Theme = "system" | "light" | "dark";
const STORAGE_KEY = "offer.theme";
function readTheme(): Theme {
  try {
    const mode = localStorage.getItem(STORAGE_KEY);
    if (mode === "light" || mode === "dark") return mode;
  } catch { /* Private browsing can disable storage. */ }
  return "system";
}

export function useTheme() {
  const [theme, setTheme] = useState(readTheme);
  useEffect(() => {
    const system = window.matchMedia("(prefers-color-scheme: dark)");
    const root = document.documentElement;
    let timer: number;
    const apply = () => {
      const next = theme === "system" ? (system.matches ? "dark" : "light") : theme;
      if (next === root.dataset.theme) return;
      window.clearTimeout(timer);
      root.classList.add("changing-theme");
      root.dataset.theme = next;
      timer = window.setTimeout(() => root.classList.remove("changing-theme"), 270);
    };
    const sync = (event: StorageEvent) => {
      if (event.key === STORAGE_KEY) setTheme(readTheme());
    };
    apply();
    system.addEventListener("change", apply);
    window.addEventListener("storage", sync);
    return () => {
      window.clearTimeout(timer);
      root.classList.remove("changing-theme");
      system.removeEventListener("change", apply);
      window.removeEventListener("storage", sync);
    };
  }, [theme]);
  const select = (mode: Theme) => {
    setTheme(mode);
    try { localStorage.setItem(STORAGE_KEY, mode); } catch { /* Keep the in-memory preference. */ }
  };
  return { theme, select };
}
