import { useCallback, useEffect, useState } from "react";
import { getMap } from "./api.js";

const THEME_KEY = "spira-li:theme";
export const REFRESH_MS = 30_000;

/**
 * Dark-mode state: follows the system preference (live) until the user
 * explicitly toggles, then the choice is persisted in localStorage.
 * Applies/removes the `dark` class on <html> so Tailwind's dark: variant works.
 */
export function useTheme() {
  const [choice, setChoice] = useState(() => localStorage.getItem(THEME_KEY));
  const [systemDark, setSystemDark] = useState(
    () => window.matchMedia("(prefers-color-scheme: dark)").matches
  );

  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = (e) => setSystemDark(e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  const dark = choice ? choice === "dark" : systemDark;

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
  }, [dark]);

  const toggle = useCallback(() => {
    const next = dark ? "light" : "dark";
    localStorage.setItem(THEME_KEY, next);
    setChoice(next);
  }, [dark]);

  return { dark, toggle };
}

/**
 * Shared /map data: fetched once, polled every REFRESH_MS, consumed by both
 * the map and the upcoming-outages panel.
 */
export function useMapData() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  const refresh = useCallback(async () => {
    try {
      setData(await getMap());
      setError(null);
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  return { data, error, refresh };
}
