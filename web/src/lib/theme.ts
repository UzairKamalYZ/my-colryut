import { useCallback, useEffect, useState } from "react";

/**
 * Light/dark theme. "system" follows `prefers-color-scheme`; an explicit choice is
 * stored in localStorage. index.html applies the stored choice before first paint.
 */
export type ThemePref = "system" | "light" | "dark";

export const THEME_KEY = "colruyt-intel:theme";
const ORDER: ThemePref[] = ["system", "light", "dark"];

function readPref(): ThemePref {
  try {
    const v = window.localStorage.getItem(THEME_KEY);
    return v === "light" || v === "dark" ? v : "system";
  } catch {
    return "system";
  }
}

function systemDark(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

function apply(pref: ThemePref): "light" | "dark" {
  const resolved = pref === "system" ? (systemDark() ? "dark" : "light") : pref;
  document.documentElement.classList.toggle("dark", resolved === "dark");
  return resolved;
}

export function useTheme() {
  const [pref, setPref] = useState<ThemePref>(readPref);
  const [resolved, setResolved] = useState<"light" | "dark">(() => apply(readPref()));

  useEffect(() => {
    setResolved(apply(pref));
    try {
      if (pref === "system") window.localStorage.removeItem(THEME_KEY);
      else window.localStorage.setItem(THEME_KEY, pref);
    } catch {
      // Storage blocked: the choice simply isn't remembered.
    }
    if (pref !== "system" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => setResolved(apply("system"));
    mq.addEventListener?.("change", onChange);
    return () => mq.removeEventListener?.("change", onChange);
  }, [pref]);

  const cycle = useCallback(() => {
    setPref((p) => ORDER[(ORDER.indexOf(p) + 1) % ORDER.length]);
  }, []);

  const next = ORDER[(ORDER.indexOf(pref) + 1) % ORDER.length];
  return { pref, resolved, cycle, next };
}
