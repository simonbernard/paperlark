<script lang="ts">
  import LoaderCircle from "@lucide/svelte/icons/loader-circle";
  import Plus from "@lucide/svelte/icons/plus";
  import Sparkles from "@lucide/svelte/icons/sparkles";
  import X from "@lucide/svelte/icons/x";
  import { untrack } from "svelte";
  import {
    message, send, type Library, type SearchFilter, type SearchPassage, type SearchPlan, type SearchResponse,
    type SearchResult,
  } from "../api";
  import PhotoGrid from "../photos/PhotoGrid.svelte";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";

  type Props = {
    q: string;
    /** Documents show as a list, photos as a grid. */
    library?: Library;
    /** Only this folder and its subfolders. */
    folder?: string;
    /** Only documents still in the inbox. */
    inbox?: boolean;
    /** The trash instead of the library. */
    deleted?: boolean;
    /** The place searched, if not the whole library, for "Nothing found in …". */
    scopeName?: string;
    /** The document open beside the results. */
    selected: string | null;
    onSelect: (id: string | null) => void;
    /** Bumped when an open document changed; the same plan runs again. */
    changes?: number;
    /** Offered when nothing is found within the folder. */
    onEverywhere?: () => void;
    /** Photos only: the one open in the full-screen viewer, which steps through the results. */
    viewing?: string | null;
  };

  let { q, library = "documents", folder, inbox = false, deleted = false, scopeName, selected, onSelect, changes = 0, onEverywhere, viewing = $bindable(null) }: Props = $props();

  const PAGE = 20;
  const NOTICES = {
    planner_failed: "The model could not read the query, so only the simple rules were applied.",
    embedding_failed: "Search by meaning is unavailable right now; results come from text only.",
  };

  let response = $state<SearchResponse | null>(null);
  let results = $state<SearchResult[]>([]);
  let loading = $state(false);
  let more = $state(false);
  // Quick results show while the model reads the query; its plan replaces them.
  let refining = $state(false);
  let error = $state("");
  // Only the latest request may show its answer.
  let latest = 0;

  /** The answer if it is still the latest; `background` keeps the shown results while it runs. */
  async function run(
    body: Record<string, unknown>, append = false, background = false,
  ): Promise<SearchResponse | null> {
    const ticket = ++latest;
    error = "";
    refining = background;
    if (append) more = true; else if (!background) loading = true;
    try {
      const answer = await send<SearchResponse>("/api/search", "POST", {
        q, library, folder_id: folder ?? null, inbox, deleted, limit: PAGE, ...body,
      });
      if (ticket !== latest) return null;
      response = answer;
      results = append ? [...results, ...answer.results] : answer.results;
      return answer;
    } catch (caught) {
      // A failed refinement keeps the quick results.
      if (ticket === latest && !background) error = message(caught).replace(/^HTTP \d+: /, "");
      return null;
    } finally {
      if (ticket === latest) { loading = false; more = false; refining = false; }
    }
  }

  // Results by the rules at once, then the model's reading if it would read the query differently.
  async function search() {
    const quick = await run({ mode: "rules" });
    if (quick?.refine) await run({ mode: "auto" }, false, true);
  }

  $effect(() => {
    void folder;
    void inbox;
    void deleted;
    response = null;
    results = [];
    if (q.trim()) void search();
  });

  // An open document may have been renamed or moved; the same plan runs again.
  $effect(() => {
    if (!changes) return;
    untrack(() => { if (response) void run({ mode: "plan", plan: response.plan }); });
  });

  function rerun(plan: SearchPlan) {
    void run({ mode: "plan", plan });
  }

  function loadMore() {
    if (response?.next_offset == null || more) return;
    void run({ mode: "plan", plan: response.plan, offset: response.next_offset }, true);
  }

  function without<T>(items: T[], index: number): T[] {
    return items.filter((_, position) => position !== index);
  }

  type Chip = { label: string; remove: (plan: SearchPlan) => SearchPlan };

  function same(a: SearchFilter, b: SearchFilter): boolean {
    return JSON.stringify(a) === JSON.stringify(b);
  }

  // A removed filter stays on offer, so it can be added again.
  function unapply(plan: SearchPlan, index: number): SearchPlan {
    const filter = plan.filters[index];
    const suggested = plan.suggested.some((item) => same(item, filter)) ? plan.suggested : [filter, ...plan.suggested].slice(0, 6);
    return { ...plan, filters: without(plan.filters, index), suggested };
  }

  function apply(filter: SearchFilter) {
    if (!response) return;
    const plan = response.plan;
    rerun({ ...plan, filters: [...plan.filters, filter], suggested: plan.suggested.filter((item) => !same(item, filter)) });
  }

  function words(key: string): string {
    const text = key.replace(/_/g, " ");
    return text.charAt(0).toUpperCase() + text.slice(1);
  }

  function day(value: string): string {
    return new Date(value + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  }

  function range(min: string | null, max: string | null, format: (value: string) => string = (value) => value): string {
    if (min !== null && max !== null) return min === max ? format(min) : `${format(min)} – ${format(max)}`;
    return min !== null ? `from ${format(min)}` : `until ${format(max as string)}`;
  }

  function filterLabel(filter: SearchFilter): string {
    switch (filter.kind) {
      case "text": return `${words(filter.key)}: ${filter.value}`;
      case "date_attribute": return `${words(filter.key)}: ${range(filter.min, filter.max, day)}`;
      case "number": return `${words(filter.key)}: ${range(filter.min, filter.max)}`;
      case "document_type": return `Type: ${filter.values.map(words).join(", ")}`;
      case "tag": return `Tag: ${filter.value}`;
      case "folder": return `In: ${filter.path || "folder"}`;
      case "library": return filter.value === "photos" ? "Photos only" : "Documents only";
      case "date": return `Date: ${range(filter.min, filter.max, day)}`;
    }
  }

  // Everything the plan does, each removable on its own.
  const chips = $derived.by<Chip[]>(() => {
    const plan = response?.plan;
    if (!plan) return [];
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
        label: plan.sort === "newest" ? "Newest first" : "Oldest first",
        remove: (p: SearchPlan) => ({ ...p, sort: "relevance" as const }),
      }] : []),
    ];
  });

  function segments(passage: SearchPassage): { text: string; mark: boolean }[] {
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

</script>

<div class="search-results">
  {#if !q.trim()}
    <p class="empty">{library === "photos" ? "Describe what is in the photo, a place, or a time, such as “beach in summer 2023”." : "Type what you are looking for: words, a partner, an invoice number, or a question such as “Telekom invoices from last year over 50 €”."}</p>
  {:else if loading && !response}
    <p class="status"><LoaderCircle class="spin" size={18} aria-hidden="true" /> Searching…</p>
  {:else}
    {#if response}
      <section class="plan" aria-label="How Paperlark read your query">
        <span class="plan-label">
          {#if response.interpreted_by === "model"}<Sparkles size={15} aria-hidden="true" />{/if}
          {response.interpreted_by === "model" ? "Understood as" : response.interpreted_by === "rules" ? "Searching for" : "Your search"}
        </span>
        {#each chips as chip (chip.label)}
          <span class="chip">
            {chip.label}
            <button class="remove" aria-label={`Remove ${chip.label}`} title="Remove" disabled={loading} onclick={() => response && rerun(chip.remove(response.plan))}>
              <X size={14} aria-hidden="true" />
            </button>
          </span>
        {:else}
          <span class="chip muted">everything</span>
        {/each}
        {#if loading}<LoaderCircle class="spin" size={16} aria-label="Searching" />{/if}
        {#if refining}<span class="refining"><LoaderCircle class="spin" size={14} aria-hidden="true" /> Reading your query…</span>{/if}
      </section>
      {#if response.suggestions.length && !error}
        <section class="plan" aria-label="Narrow the results">
          <span class="plan-label">Narrow down</span>
          {#each response.suggestions as suggestion (JSON.stringify(suggestion.filter))}
            <button class="chip suggestion" disabled={loading} onclick={() => apply(suggestion.filter)}>
              <Plus size={14} aria-hidden="true" />
              {filterLabel(suggestion.filter)}
              <span class="chip-count">{suggestion.count}</span>
            </button>
          {/each}
        </section>
      {/if}
      {#if response.notices.length}
        <div class="notes">
          {#each response.notices as notice (notice)}<p>{NOTICES[notice]}</p>{/each}
        </div>
      {/if}
    {/if}

    {#if error}
      <Alert>{error}</Alert>
    {:else if response}
      {#if !results.length}
        <p class="empty">
          Nothing found{scopeName ? ` in ${scopeName}` : ""}.
          {#if response.plan.filters.length || response.plan.exact.length}Remove a condition above to widen the search.{/if}
          {#if scopeName && onEverywhere}<button class="link" onclick={onEverywhere}>Search everywhere</button>{/if}
        </p>
      {:else}
        <p class="count">{response.total === 1 ? "1 result" : `${response.total} results`}</p>
        {#if library === "photos"}
          <PhotoGrid
            items={results.map((result) => ({ id: result.id, name: result.filename, day: null, preview: true }))}
            timeline={false}
            {selected}
            {onSelect}
            bind:viewing
            hasMore={response.next_offset !== null}
            onMore={loadMore}
            loading={more}
          />
        {:else}
        <ul class="results">
          {#each results as result (result.id)}
            <li>
              <button
                class={["result", { selected: result.id === selected }]}
                aria-current={result.id === selected ? "true" : undefined}
                onclick={() => onSelect(result.id === selected ? null : result.id)}
              >
                <span class="name">{result.filename}</span>
                {#if result.folders.length}
                  <span class="folders">{result.folders.map((folder) => folder.path).join(", ")}</span>
                {/if}
                {#if result.passage}
                  <span class="passage">
                    {#each segments(result.passage) as part, at (at)}{#if part.mark}<mark>{part.text}</mark>{:else}{part.text}{/if}{/each}
                  </span>
                {/if}
              </button>
            </li>
          {/each}
        </ul>
        {/if}
        {#if response.next_offset !== null && library !== "photos"}
          <div class="more"><Button variant="secondary" onclick={loadMore} disabled={more}>{more ? "Loading…" : "Show more"}</Button></div>
        {/if}
      {/if}
    {/if}
  {/if}
</div>

<style>
  .search-results { min-width: 0; display: grid; align-content: start; gap: 1.25rem; }
  .link {
    padding: 0;
    border: none;
    border-radius: 4px;
    background: none;
    color: var(--color-accent);
    font: inherit;
    font-weight: 600;
    cursor: pointer;
  }
  .link:hover { text-decoration: underline; }
  .link:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .status, .empty, .count { margin: 0; color: var(--color-muted); font-size: var(--type-small); }
  .status { display: flex; align-items: center; gap: .5rem; }
  .plan { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }
  .plan-label { display: inline-flex; align-items: center; gap: .35rem; margin-right: .25rem; color: var(--color-muted); font-size: var(--type-small); font-weight: 650; }
  .plan-label :global(svg) { color: var(--color-accent); }
  .refining { display: inline-flex; align-items: center; gap: .35rem; color: var(--color-muted); font-size: var(--type-small); }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: .3rem;
    min-height: 2rem;
    padding: 0 .35rem 0 .8rem;
    border-radius: 999px;
    background: var(--color-accent-soft);
    color: var(--color-accent-hover);
    font-size: var(--type-small);
    font-weight: 600;
  }
  .chip.muted { padding-right: .8rem; background: var(--color-surface-muted); color: var(--color-muted); }
  /* Offered, not applied: outlined until clicked. */
  .chip.suggestion {
    padding: 0 .8rem 0 .55rem;
    border: none;
    background: var(--color-surface);
    box-shadow: inset 0 0 0 1px var(--color-line-strong);
    color: var(--color-ink);
    font-family: var(--font-body);
    font-weight: 500;
    cursor: pointer;
    transition: box-shadow .15s ease, color .15s ease;
  }
  .chip.suggestion:hover { box-shadow: inset 0 0 0 1px var(--color-accent-light); color: var(--color-accent-hover); }
  .chip.suggestion:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .chip.suggestion:disabled { cursor: default; opacity: .6; }
  .chip-count { color: var(--color-muted); font-size: var(--type-caption); font-weight: 650; }
  .remove {
    width: 1.5rem;
    height: 1.5rem;
    display: grid;
    place-items: center;
    padding: 0;
    border: none;
    border-radius: 999px;
    background: transparent;
    color: inherit;
    cursor: pointer;
  }
  .remove:hover { background: var(--color-surface); }
  .remove:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .remove:disabled { cursor: default; opacity: .5; }
  .notes { display: grid; gap: .25rem; color: var(--color-muted); font-size: var(--type-caption); }
  .notes p { margin: 0; }
  .results { display: grid; gap: .25rem; margin: 0 -.9rem; padding: 0; list-style: none; }
  .result {
    width: 100%;
    display: grid;
    gap: .2rem;
    padding: .8rem .9rem;
    border: none;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--type-small);
    text-align: left;
    cursor: pointer;
  }
  .result:hover { background: var(--color-surface-muted); box-shadow: var(--shadow-sm); }
  .result.selected { background: var(--color-accent-soft); box-shadow: none; }
  .result:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .name { min-width: 0; overflow: hidden; font-weight: 650; text-overflow: ellipsis; white-space: nowrap; }
  .folders { min-width: 0; overflow: hidden; color: var(--color-muted); text-overflow: ellipsis; white-space: nowrap; }
  .passage {
    margin-top: .15rem;
    display: -webkit-box;
    overflow: hidden;
    color: var(--color-ink);
    line-height: 1.45;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
  }
  .passage mark { border-radius: 3px; background: var(--color-accent-muted); color: inherit; }
  .more { display: flex; justify-content: center; }
  :global(.spin) { animation: spin 1.2s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { :global(.spin) { animation: none; } }
  @media (forced-colors: active) { .remove:focus-visible, .result:focus-visible { outline: 2px solid; } }
</style>
