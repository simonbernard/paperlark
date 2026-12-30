// The interface speaks the library's language, the one Paperlark writes in;
// before sign-in, the browser's. Messages read the locale reactively, so a
// change re-renders text without reloading the page.

import { m } from "../paraglide/messages";
import {
  baseLocale, extractLocaleFromNavigator, isLocale, locales, overwriteGetLocale, overwriteSetLocale, type Locale,
} from "../paraglide/runtime";
import { request } from "./api";
import type { Option } from "./ui/types";

let current = $state<Locale>(extractLocaleFromNavigator() ?? baseLocale);

export function locale(): Locale {
  return current;
}

/** Switches the interface to `language` if it is one the interface speaks. */
export function setLanguage(language: string): void {
  if (!isLocale(language)) return;
  current = language;
  document.documentElement.lang = language;
}

/** Takes the signed-in library's language; keeps the current one if the settings cannot be read. */
export async function loadLibraryLanguage(): Promise<void> {
  try {
    const filing = await request<{ settings: { language: string } }>("/api/settings");
    setLanguage(filing.settings.language);
  } catch { /* The interface stays readable in the browser's language. */ }
}

const LANGUAGE_NAMES: Record<Locale, () => string> = { de: m.common_language_de, en: m.common_language_en };

/** A language's name in that language, e.g. "Deutsch". */
export function languageName(language: string): string {
  return isLocale(language) ? LANGUAGE_NAMES[language]() : language;
}

export function languageOptions(languages: readonly string[] = locales): Option[] {
  return languages.map((language) => ({ value: language, label: languageName(language) }));
}

overwriteGetLocale(() => current);
overwriteSetLocale((language) => setLanguage(language));
document.documentElement.lang = current;
