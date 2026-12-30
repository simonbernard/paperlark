// How dates and sizes read on screen, in the interface language.

import { locale } from "./i18n.svelte";

/** Dates without a time (YYYY-MM-DD) are local days; `new Date` would read them as UTC. */
function parse(value: string): Date {
  return new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00:00` : value);
}

/** "3 March 2026" with `long`, "3 Mar 2026" with `short`. */
export function formatDate(value: string, month: "long" | "short" = "short"): string {
  return parse(value).toLocaleDateString(locale(), { day: "numeric", month, year: "numeric" });
}

/** "3 Mar 2026, 14:05"; without the year when `year` is false. */
export function formatDateTime(value: string, year = true): string {
  return parse(value).toLocaleString(locale(), {
    day: "numeric", month: "short", ...(year ? { year: "numeric" } : {}), hour: "2-digit", minute: "2-digit",
  });
}

/** "March 2026", from a YYYY-MM key. */
export function formatMonth(key: string): string {
  const [year, month] = key.split("-").map(Number);
  return new Date(year, month - 1, 1).toLocaleDateString(locale(), { month: "long", year: "numeric" });
}

export function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  const decimal = new Intl.NumberFormat(locale(), { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  if (size < 1024 * 1024) return `${decimal.format(size / 1024)} KiB`;
  return `${decimal.format(size / 1024 / 1024)} MiB`;
}
