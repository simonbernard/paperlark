<script lang="ts">
  import ExternalLink from "@lucide/svelte/icons/external-link";
  import Plus from "@lucide/svelte/icons/plus";
  import SearchIcon from "@lucide/svelte/icons/search";
  import Sparkles from "@lucide/svelte/icons/sparkles";
  import { listen } from "@tauri-apps/api/event";
  import { onMount, tick } from "svelte";
  import type { Library, SearchPlan, SearchResponse, SearchResult } from "$frontend/lib/api";
  import { setLanguage } from "$frontend/lib/i18n.svelte";
  import {
    filterLabel, interpretedLabel, NOTICES, passageSegments, planChips, withFilter,
  } from "$frontend/lib/search/plan";
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import Button from "$frontend/lib/ui/Button.svelte";
  import Chip from "$frontend/lib/ui/Chip.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import Spinner from "$frontend/lib/ui/Spinner.svelte";
  import { m } from "$frontend/paraglide/messages";
  import {
    hidePalette, loadAccount, message, openResult, previewSrc, resizePalette, search, showWindow, type SearchRequest,
  } from "./core";
  import LibraryMenu from "./LibraryMenu.svelte";
  import PhotoInfo from "./PhotoInfo.svelte";
  import Preview from "./Preview.svelte";

  const PAGE = 20;
  // Waits for a pause in typing before asking the server.
  const DEBOUNCE_MS = 180;
  // Photos per row in the grid, beside the preview; the arrow keys move by it.
  const COLUMNS = 3;
  // The window's width; its height follows the content, like Spotlight.
  const WIDTH = 744;
  // Wider while there are results, for the preview beside them.
  const WIDE = 1004;
  // Opens the chosen result without leaving the keyboard.
  const OPEN_KEYS = /Mac/.test(navigator.userAgent) ? "⌘⏎" : "Ctrl+⏎";
  // Room below the search field for the open library list, which the window would clip.
  const MENU_HEIGHT = 230;

  let input = $state<HTMLInputElement>();
  let root = $state<HTMLDivElement>();
  let contentHeight = $state(0);
  let menuOpen = $state(false);
  let q = $state("");
  let library = $state<Library>("documents");
  let signedIn = $state<boolean | null>(null);
  let response = $state<SearchResponse | null>(null);
  let results = $state<SearchResult[]>([]);
  let selected = $state(0);
  let loading = $state(false);
  let refining = $state(false);
  let more = $state(false);
  let error = $state("");
  // Only the latest request may show its answer.
  let latest = 0;
  // The quick search waiting for a pause in typing.
  let pending: ReturnType<typeof setTimeout> | undefined;

  async function checkAccount() {
    try {
      const account = await loadAccount();
      signedIn = account !== null;
      if (account?.language) setLanguage(account.language);
    } catch {
      signedIn = false;
    }
  }

  async function focusQuery() {
    await tick();
    input?.focus();
    input?.select();
  }

  onMount(() => {
    void checkAccount();
    void focusQuery();
    const unlisten = listen("palette-shown", () => {
      // Signing in happens in the main window; look again each time.
      if (!signedIn) void checkAccount();
      void focusQuery();
    });
    return () => void unlisten.then((stop) => stop());
  });

  async function run(body: Partial<SearchRequest>, append = false, background = false): Promise<SearchResponse | null> {
    const ticket = ++latest;
    error = "";
    refining = background;
    if (append) more = true; else if (!background) loading = true;
    try {
      const answer = await search({ q, library, mode: "rules", limit: PAGE, ...body });
      if (ticket !== latest) return null;
      response = answer;
      results = append ? [...results, ...answer.results] : answer.results;
      if (!append) selected = 0;
      return answer;
    } catch (caught) {
      // A failed refinement keeps the quick results.
      if (ticket === latest && !background) error = message(caught);
      return null;
    } finally {
      if (ticket === latest) { loading = false; more = false; refining = false; }
    }
  }

  // Results by the rules at once, then the model's reading if it would read the query differently.
  $effect(() => {
    const query = q.trim();
    void library;
    if (!query || !signedIn) {
      latest++;
      response = null;
      results = [];
      loading = false;
      return;
    }
    pending = setTimeout(async () => {
      pending = undefined;
      const quick = await run({ mode: "rules" });
      if (quick?.refine) await run({ mode: "auto" }, false, true);
    }, DEBOUNCE_MS);
    return () => clearTimeout(pending);
  });

  // Enter confirms the query: the full reading at once, without waiting for a pause in typing.
  function submit() {
    if (!q.trim() || !signedIn) return;
    if (!pending && response?.interpreted_by === "model") return;
    clearTimeout(pending);
    pending = undefined;
    void run({ mode: "auto" });
  }

  function rerun(plan: SearchPlan) {
    void run({ mode: "plan", plan });
    void focusQuery();
  }

  function loadMore() {
    if (response?.next_offset == null || more || !response) return;
    void run({ mode: "plan", plan: response.plan, offset: response.next_offset }, true);
  }

  async function open(index = selected) {
    const result = searching ? results[index] : undefined;
    if (!result) return;
    try {
      await openResult(result.id, library);
    } catch (caught) {
      error = message(caught);
    }
  }

  function move(by: number) {
    if (!results.length) return;
    selected = Math.min(results.length - 1, Math.max(0, selected + by));
    if (selected >= results.length - 3) loadMore();
    void tick().then(() => document.querySelector("[data-selected='true']")?.scrollIntoView({ block: "nearest" }));
  }

  function keydown(event: KeyboardEvent) {
    // The open library list handles its own keys.
    if (menuOpen) return;
    const photos = library === "photos";
    if (event.key === "Escape") {
      event.preventDefault();
      void hidePalette();
    } else if (event.key === "Tab") {
      event.preventDefault();
      library = photos ? "documents" : "photos";
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      move(photos ? COLUMNS : 1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      move(photos ? -COLUMNS : -1);
    } else if (photos && event.key === "ArrowRight" && event.target !== input) {
      move(1);
    } else if (photos && event.key === "ArrowLeft" && event.target !== input) {
      move(-1);
    } else if (event.key === "Enter" && !event.isComposing && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      void open();
    } else if (event.key === "Enter" && !event.isComposing && event.target === input) {
      event.preventDefault();
      submit();
    }
  }

  const chips = $derived(response ? planChips(response.plan) : []);
  // Just the search field until there is something to show below it.
  // A query that names nothing, e.g. a single letter, finds everything; that is no search.
  const searching = $derived(!!q.trim() && response !== null && chips.length > 0);
  const expanded = $derived(signedIn === false || !!error || searching);
  const withPreview = $derived(searching && !error && signedIn === true && results.length > 0);
  const chosen = $derived(withPreview ? results[selected] : undefined);

  $effect(() => {
    if (!root) return;
    const observer = new ResizeObserver(() => (contentHeight = Math.ceil(root!.getBoundingClientRect().height)));
    observer.observe(root);
    return () => observer.disconnect();
  });

  $effect(() => {
    if (!contentHeight) return;
    const height = menuOpen ? Math.max(contentHeight, MENU_HEIGHT) : contentHeight;
    void resizePalette(withPreview ? WIDE : WIDTH, height);
  });
</script>

<svelte:window onkeydown={keydown} />

<!-- The window is transparent and a little larger than the search, for its shadow; a click
     on that margin counts as a click elsewhere. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="palette" bind:this={root} onclick={(event) => { if (event.target === root) void hidePalette(); }}>
  <header class="bar">
    <label class="query">
      <SearchIcon size={22} aria-hidden="true" />
      <span class="sr-only">{m.desktop_search_label()}</span>
      <input
        bind:this={input} bind:value={q} type="search" spellcheck="false" autocomplete="off"
        placeholder={library === "photos" ? m.desktop_search_placeholder_photos() : m.desktop_search_placeholder_documents()}
      />
    </label>
    {#if loading}<Spinner size={16} label={m.search_searching_label()} />{/if}
    <LibraryMenu bind:value={library} bind:open={menuOpen} onPicked={() => void focusQuery()} />
  </header>

  {#if expanded}
  <section class="panel">
  {#if response && signedIn && searching}
    <div class="plan" aria-label={m.search_plan_label()}>
      <span class="plan-label">
        {#if response.interpreted_by === "model"}<Sparkles size={14} aria-hidden="true" />{/if}
        {interpretedLabel(response)}
      </span>
      {#each chips as chip, index (index)}
        <Chip removeLabel={m.search_remove({ label: chip.label })} disabled={loading} onRemove={() => response && rerun(chip.remove(response.plan))}>
          {chip.label}
        </Chip>
      {/each}
      {#each response.suggestions as suggestion, index (index)}
        <Chip tone="raised" icon={Plus} count={suggestion.count} disabled={loading} onclick={() => response && rerun(withFilter(response.plan, suggestion.filter))}>
          {filterLabel(suggestion.filter)}
        </Chip>
      {/each}
      {#if refining}<span class="refining"><Spinner size={12} /> {m.search_reading_query()}</span>{/if}
    </div>
  {/if}

  <div class={["body", { split: withPreview }]}>
  <div class="results">
    {#if signedIn === false}
      <div class="empty">
        <Note size="body">{m.desktop_search_signed_out()}</Note>
        <div><Button variant="secondary" onclick={() => void showWindow()}>{m.desktop_tray_open()}</Button></div>
      </div>
    {:else if error}
      <div class="empty"><Alert>{error}</Alert></div>
    {:else if !searching}
      <!-- Signed in, no error, and the query names nothing yet: nothing to list. -->
    {:else if response && !results.length}
      <div class="empty">
        <Note size="body">
          {m.search_nothing_found()}
          {#if response.plan.filters.length || response.plan.exact.length}{m.search_widen()}{/if}
        </Note>
      </div>
    {:else if library === "photos"}
      <ul class="grid" style:--columns={COLUMNS}>
        {#each results as result, index (result.id)}
          <li>
            <!-- Like the web interface's grid: just the photo; its name is for the tooltip and screen readers. -->
            <button
              class="tile" data-selected={index === selected} aria-label={result.filename} title={result.filename}
              onclick={() => (selected = index)} ondblclick={() => void open(index)}
            >
              <img src={previewSrc(result.id)} alt="" loading="lazy" decoding="async" />
            </button>
          </li>
        {/each}
      </ul>
    {:else}
      <ul class="list">
        {#each results as result, index (result.id)}
          <li>
            <button class="row" data-selected={index === selected} onclick={() => (selected = index)} ondblclick={() => void open(index)}>
              <span class="name">{result.filename}</span>
              {#if result.folders.length}<span class="folders">{result.folders.map((folder) => folder.path).join(", ")}</span>{/if}
              {#if result.passage}
                <span class="passage">
                  {#each passageSegments(result.passage) as part, at (at)}{#if part.mark}<mark>{part.text}</mark>{:else}{part.text}{/if}{/each}
                </span>
              {/if}
            </button>
          </li>
        {/each}
      </ul>
    {/if}
    {#if response?.notices.length}
      <div class="notes">{#each response.notices as notice (notice)}<Note size="caption">{NOTICES[notice]()}</Note>{/each}</div>
    {/if}
  </div>
  {#if chosen}
    <aside class="side">
      {#if library === "photos"}
        <!-- The tile already shows the photo; beside it, what the tile can't show. -->
        <PhotoInfo id={chosen.id} />
      {:else}
        <Preview id={chosen.id} name={chosen.filename} />
      {/if}
      <!-- Room for "Show in Finder" once folders sync. -->
      <div class="actions">
        <button class="action" onclick={() => void open()}>
          <ExternalLink size={13} aria-hidden="true" />{m.desktop_search_open_in_browser()}
        </button>
      </div>
    </aside>
  {/if}
  </div>

  <footer>
    <span><kbd>⏎</kbd> {m.desktop_search_submit()}</span>
    <span><kbd>{OPEN_KEYS}</kbd> {m.desktop_search_open_in_browser()}</span>
    <span><kbd>↑↓</kbd> {m.desktop_search_choose()}</span>
    <span><kbd>⇥</kbd> {m.desktop_search_switch_library()}</span>
    <span><kbd>esc</kbd> {m.desktop_search_close()}</span>
    {#if response}<span class="total">{m.search_results({ count: response.total })}</span>{/if}
  </footer>
  </section>
  {/if}
</div>

<style>
  /* Only the search and its results are visible; the window around them is transparent. */
  :global(html), :global(body) { overflow: hidden; background: transparent; }
  /* The margin holds the whole shadow; the window's edge would cut it off. */
  .palette { display: grid; gap: .6rem; padding: 1.25rem 2rem 2.75rem; }
  /* Like the search on the web interface's home page. */
  .bar {
    min-height: 3.75rem;
    display: flex;
    align-items: center;
    gap: .75rem;
    padding: 0 .55rem 0 1.25rem;
    border-radius: var(--radius-full);
    background: var(--color-surface);
    box-shadow: var(--shadow-md);
    transition: box-shadow var(--duration-fast) var(--ease);
  }
  /* As on the web home page, the whole field glows while typing, not the input inside it. */
  .bar:has(input:focus-visible) { box-shadow: var(--shadow-focus); }
  input:focus-visible { box-shadow: none; }
  /* Spacing and tinted surfaces separate the parts, no lines. */
  .panel {
    display: grid;
    gap: .35rem;
    padding: .5rem;
    overflow: hidden;
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-md);
  }
  .query { flex: 1; display: flex; align-items: center; gap: .9rem; color: var(--color-muted); }
  input {
    flex: 1;
    min-width: 0;
    border: none;
    outline: none;
    background: transparent;
    color: var(--color-ink);
    font: inherit;
    font-size: var(--type-lead);
  }
  input::placeholder { color: var(--color-placeholder); }
  input::-webkit-search-cancel-button { display: none; }
  .plan { display: flex; flex-wrap: wrap; align-items: center; gap: .4rem; padding: .35rem .5rem .25rem; }
  .plan-label { display: inline-flex; align-items: center; gap: .3rem; color: var(--color-muted); font-size: var(--type-caption); font-weight: var(--weight-semibold); }
  .plan-label :global(svg) { color: var(--color-accent); }
  .refining { display: inline-flex; align-items: center; gap: .35rem; color: var(--color-muted); font-size: var(--type-caption); }
  .body { display: grid; }
  .split { grid-template-columns: minmax(0, 1fr) 20rem; gap: .5rem; }
  /* Tall enough for a whole A4 page beside the results. */
  .results { max-height: 28rem; overflow: auto; }
  .split .results { height: 28rem; }
  .side { height: 28rem; min-width: 0; display: grid; grid-template-rows: minmax(0, 1fr) auto; }
  .actions { display: flex; flex-wrap: wrap; justify-content: center; gap: .25rem .9rem; padding: 0 .5rem .2rem; }
  .action {
    display: inline-flex;
    align-items: center;
    gap: .3rem;
    padding: .2rem .4rem;
    border: none;
    border-radius: var(--radius-xs);
    background: transparent;
    color: var(--color-muted);
    font: inherit;
    font-size: var(--type-caption);
    font-weight: var(--weight-medium);
    cursor: pointer;
    transition: color var(--duration-fast) var(--ease);
  }
  .action:hover { color: var(--color-accent); }
  .empty { display: grid; gap: .9rem; padding: 1rem .75rem; }
  .list, .grid { margin: 0; padding: 0; list-style: none; }
  .list { display: grid; gap: .1rem; }
  .row, .tile {
    width: 100%;
    border: none;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-ink);
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .row { display: grid; gap: .1rem; padding: .6rem .8rem; border-radius: var(--radius-md); font-size: var(--type-small); }
  .row[data-selected="true"] { background: var(--color-accent-soft); }
  .name, .folders { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .name { font-weight: var(--weight-semibold); }
  .folders { color: var(--color-muted); font-size: var(--type-caption); }
  .passage {
    color: var(--color-muted);
    display: -webkit-box;
    overflow: hidden;
    line-height: 1.4;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
  }
  .passage mark { border-radius: var(--radius-xs); background: var(--color-accent-muted); color: var(--color-ink); }
  .grid { display: grid; grid-template-columns: repeat(var(--columns), 1fr); gap: .4rem; padding: .3rem; }
  .tile { aspect-ratio: 1; display: block; overflow: hidden; padding: 0; background: var(--color-surface-muted); }
  .tile img { width: 100%; height: 100%; display: block; object-fit: cover; transition: filter var(--duration-medium) var(--ease); }
  .tile:hover img { filter: brightness(.92); }
  /* The chosen photo stands out by the accent glow, as in the web interface. */
  .tile[data-selected="true"] { background: var(--color-surface-muted); box-shadow: var(--shadow-focus); }
  .notes { display: grid; gap: .2rem; padding: .5rem .75rem; }
  footer {
    display: flex;
    flex-wrap: wrap;
    gap: .35rem 1.1rem;
    padding: .3rem .5rem .1rem;
    color: var(--color-muted);
    font-size: var(--type-caption);
  }
  .total { margin-left: auto; }
  kbd {
    margin-right: .15rem;
    padding: .05rem .35rem;
    border-radius: var(--radius-xs);
    background: var(--color-surface-muted);
    color: var(--color-ink);
    font-family: inherit;
    font-size: inherit;
  }
</style>
