// How a document's facts read, in the web interface and the desktop app alike.

import type { Fact } from "./api";
import { formatDate } from "./format";
import { locale } from "./i18n.svelte";

/** The fact's name in the interface's language; its value stays in the library's. */
export function factLabel(fact: Fact): string {
  return fact.labels[locale()];
}

export function factValue(fact: Fact): string {
  if (fact.value_type === "date" && /^\d{4}-\d{2}-\d{2}$/.test(fact.value)) return formatDate(fact.value, "long");
  return fact.value;
}
