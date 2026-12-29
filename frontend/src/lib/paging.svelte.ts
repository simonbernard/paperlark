// Paged listings: the API returns `{ items, next }`; `next` goes back as `after` for the following page.
import { message, request } from "./api";

export type Page<T> = { items: T[]; next: string | null };

/** A listing loaded page by page, as far as the user scrolls. */
export class Pager<T> {
  items = $state<T[]>([]);
  next = $state<string | null>(null);
  loading = $state(true);
  loadingMore = $state(false);
  error = $state("");
  readonly size: number;
  #url = "";
  // Only the latest load may show its answer; a refresh also outdates a page still coming in.
  #ticket = 0;

  constructor(size: number) {
    this.size = size;
  }

  /** Shows another listing from its first page. */
  open(url: string) {
    this.#url = url;
    this.items = [];
    this.next = null;
    this.loading = true;
    void this.#load(0);
  }

  /** Loads the listing again as far as it is shown, so the scroll position stays. */
  refresh() {
    void this.#load(this.items.length);
  }

  async more() {
    if (!this.next || this.loadingMore) return;
    const ticket = this.#ticket;
    this.loadingMore = true;
    try {
      const page = await this.#fetch(this.next);
      if (ticket !== this.#ticket) return;
      this.items = [...this.items, ...page.items];
      this.next = page.next;
    } catch (caught) {
      if (ticket === this.#ticket) this.error = message(caught);
    } finally {
      this.loadingMore = false;
    }
  }

  async #load(keep: number) {
    const ticket = ++this.#ticket;
    this.error = "";
    try {
      const collected: T[] = [];
      let next: string | null = null;
      do {
        const page: Page<T> = await this.#fetch(next);
        if (ticket !== this.#ticket) return;
        collected.push(...page.items);
        next = page.next;
      } while (next && collected.length < keep);
      this.items = collected;
      this.next = next;
    } catch (caught) {
      if (ticket === this.#ticket) this.error = message(caught);
    } finally {
      if (ticket === this.#ticket) this.loading = false;
    }
  }

  #fetch(after: string | null): Promise<Page<T>> {
    const url = new URL(this.#url, window.location.origin);
    url.searchParams.set("limit", String(this.size));
    if (after) url.searchParams.set("after", after);
    return request<Page<T>>(url.pathname + url.search);
  }
}
