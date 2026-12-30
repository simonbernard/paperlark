// The parts of a search that every view shows the same way: the plan as removable chips,
// offered filters, and passages with their matches. Used by the web interface and the
// desktop app's quick search.

import { m } from "../../paraglide/messages";
import type { SearchFilter, SearchPassage, SearchPlan, SearchResponse } from "../api";
import { documentTypeName } from "../documentTypes";
import { formatDate } from "../format";

export const NOTICES: Record<SearchResponse["notices"][number], () => string> = {
  planner_failed: m.search_notice_planner_failed,
  embedding_failed: m.search_notice_embedding_failed,
};

/** One thing the plan does, removable on its own. */
export type PlanChip = { label: string; remove: (plan: SearchPlan) => SearchPlan };

function without<T>(items: T[], index: number): T[] {
  return items.filter((_, position) => position !== index);
}

function same(a: SearchFilter, b: SearchFilter): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

// A removed filter stays on offer, so it can be added again.
function unapply(plan: SearchPlan, index: number): SearchPlan {
  const filter = plan.filters[index];
  const suggested = plan.suggested.some((item) => same(item, filter)) ? plan.suggested : [filter, ...plan.suggested].slice(0, 6);
  return { ...plan, filters: without(plan.filters, index), suggested };
}

/** The plan with an offered filter applied. */
export function withFilter(plan: SearchPlan, filter: SearchFilter): SearchPlan {
  return { ...plan, filters: [...plan.filters, filter], suggested: plan.suggested.filter((item) => !same(item, filter)) };
}

function words(key: string): string {
  const text = key.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function range(min: string | null, max: string | null, format: (value: string) => string = String): string {
  if (min !== null && max !== null) return min === max ? format(min) : `${format(min)} – ${format(max)}`;
  return min !== null ? m.search_range_from({ value: format(min) }) : m.search_range_until({ value: format(max as string) });
}

export function filterLabel(filter: SearchFilter): string {
  switch (filter.kind) {
    case "text": return `${words(filter.key)}: ${filter.value}`;
    case "date_attribute": return `${words(filter.key)}: ${range(filter.min, filter.max, formatDate)}`;
    case "number": return `${words(filter.key)}: ${range(filter.min, filter.max)}`;
    case "document_type": return m.search_filter_type({ types: filter.values.map(documentTypeName).join(", ") });
    case "tag": return m.search_filter_tag({ tag: filter.value });
    case "folder": return m.search_filter_in({ path: filter.path || m.search_filter_folder() });
    case "library": return filter.value === "photos" ? m.search_filter_photos_only() : m.search_filter_documents_only();
    case "date": return m.search_filter_date({ range: range(filter.min, filter.max, formatDate) });
  }
}

/** Everything the plan does. Two chips can read the same, e.g. a date filter and a fact
 * named "date", so lists of them are keyed by position. */
export function planChips(plan: SearchPlan): PlanChip[] {
  return [
    ...plan.filters.map((filter, index) => ({
      label: filterLabel(filter), remove: (p: SearchPlan) => unapply(p, index),
    })),
    ...plan.exact.map((phrase, index) => ({
      label: `“${phrase}”`, remove: (p: SearchPlan) => ({ ...p, exact: without(p.exact, index) }),
    })),
    // Words and meaning are two ways of searching for the same thing, so they are one chip.
    ...(plan.text || plan.semantic ? [{
      label: plan.semantic || plan.text, remove: (p: SearchPlan) => ({ ...p, text: "", semantic: "" }),
    }] : []),
    ...(plan.sort !== "relevance" ? [{
      label: plan.sort === "newest" ? m.search_sort_newest() : m.search_sort_oldest(),
      remove: (p: SearchPlan) => ({ ...p, sort: "relevance" as const }),
    }] : []),
  ];
}

/** The passage split at its matches, for marking them. */
export function passageSegments(passage: SearchPassage): { text: string; mark: boolean }[] {
  const parts = [];
  let at = 0;
  for (const [start, end] of passage.highlights) {
    if (start > at) parts.push({ text: passage.text.slice(at, start), mark: false });
    parts.push({ text: passage.text.slice(start, end), mark: true });
    at = end;
  }
  if (at < passage.text.length) parts.push({ text: passage.text.slice(at), mark: false });
  return parts;
}

/** What the plan label says: read by the model, by the rules, or edited by the user. */
export function interpretedLabel(response: SearchResponse): string {
  return response.interpreted_by === "model" ? m.search_understood_as()
    : response.interpreted_by === "rules" ? m.search_searching_for()
    : m.search_your_search();
}
