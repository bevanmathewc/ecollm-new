import { readChoice, saveChoice } from "./localChoice";

export type Theme = "light" | "dark";
const KEY = "ecolm_theme";

export function storedTheme(): Theme {
  return readChoice(KEY) === "dark" ? "dark" : "light";
}

export function applyTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
}

export function chooseTheme(theme: Theme): void {
  applyTheme(theme);
  saveChoice(KEY, theme);
}
