import { useEffect, useState } from "react";

export type ThemePref = "system" | "light" | "dark";
const KEY = "ks-theme";

function resolve(pref: ThemePref): "light" | "dark" {
  if (pref !== "system") return pref;
  return matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/** Theme preference persisted in localStorage; "system" follows the OS and reacts to changes. */
export function useTheme() {
  const [pref, setPref] = useState<ThemePref>(() => (localStorage.getItem(KEY) as ThemePref) || "system");
  useEffect(() => {
    const apply = () => { document.documentElement.dataset.theme = resolve(pref); };
    apply();
    localStorage.setItem(KEY, pref);
    const mq = matchMedia("(prefers-color-scheme: dark)");
    mq.addEventListener("change", apply);
    return () => mq.removeEventListener("change", apply);
  }, [pref]);
  return { pref, setPref, resolved: resolve(pref) };
}
