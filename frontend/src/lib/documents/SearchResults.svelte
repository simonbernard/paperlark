<script lang="ts">
  import Plus from "@lucide/svelte/icons/plus";
  import Sparkles from "@lucide/svelte/icons/sparkles";
  import { untrack } from "svelte";
  import { m } from "../../paraglide/messages";
  import {
    message, send, type Library, type SearchFilter, type SearchPassage, type SearchPlan, type SearchResponse,
    type SearchResult,
  } from "../api";
  import { documentTypeName } from "../documentTypes";
  import { formatDate } from "../format";
  import PhotoGrid from "../photos/PhotoGrid.svelte";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Chip from "../ui/Chip.svelte";
  import List from "../ui/List.svelte";
  import ListRow from "../ui/ListRow.svelte";
  import LoadMore from "../ui/LoadMore.svelte";
  import Note from "../ui/Note.svelte";
  import Spinner from "../ui/Spinner.svelte";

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
    planner_failed: m.search_notice_planner_failed,
    embedding_failed: m.search_notice_embedding_failed,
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
      if (ticket === latest && !background) error = message(caught);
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

  type PlanChip = { label: string; remove: (plan: SearchPlan) => SearchPlan };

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

  function range(min: string | null, max: string | null, format: (value: string) => string = String): string {
    if (min !== null && max !== null) return min === max ? format(min) : `${format(min)} – ${format(max)}`;
    return min !== null ? m.search_range_from({ value: format(min) }) : m.search_range_until({ value: format(max as string) });
  }

  function filterLabel(filter: SearchFilter): string {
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

  // Everything the plan does, each removable on its own. Two chips can read the same, e.g. a
  // date filter and a fact named "date", so the list is keyed by position.
  const chips = $derived.by<PlanChip[]>(() => {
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
        label: plan.sort === "newest" ? m.search_sort_newest() : m.search_sort_oldest(),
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
    <Note size="body">{library === "photos" ? m.search_hint_photos() : m.search_hint_documents()}</Note>
  {:else if loading && !response}
    <p class="status"><Spinner /> {m.search_searching()}</p>
  {:else}
    {#if response}
      <section class="plan" aria-label={m.search_plan_label()}>
        <span class="plan-label">
          {#if response.interpreted_by === "model"}<Sparkles size={15} aria-hidden="true" />{/if}
          {response.interpreted_by === "model" ? m.search_understood_as() : response.interpreted_by === "rules" ? m.search_searching_for() : m.search_your_search()}
        </span>
        {#each chips as chip, index (index)}
          <Chip size="md" removeLabel={m.search_remove({ label: chip.label })} disabled={loading} onRemove={() => response && rerun(chip.remove(response.plan))}>
            {chip.label}
          </Chip>
        {:else}
          <Chip size="md" tone="muted">{m.search_everything()}</Chip>
        {/each}
        {#if loading}<Spinner size={16} label={m.search_searching_label()} />{/if}
        {#if refining}<span class="status"><Spinner size={14} /> {m.search_reading_query()}</span>{/if}
      </section>
      {#if response.suggestions.length && !error}
        <!-- Offered, not applied: raised until clicked. -->
        <section class="plan" aria-label={m.search_narrow_label()}>
          <span class="plan-label">{m.search_narrow_down()}</span>
          {#each response.suggestions as suggestion, index (index)}
            <Chip size="md" tone="raised" icon={Plus} count={suggestion.count} disabled={loading} onclick={() => apply(suggestion.filter)}>
              {filterLabel(suggestion.filter)}
            </Chip>
          {/each}
        </section>
      {/if}
      {#if response.notices.length}
        <div class="notes">
          {#each response.notices as notice (notice)}<Note size="caption">{NOTICES[notice]()}</Note>{/each}
        </div>
      {/if}
    {/if}

    {#if error}
      <Alert>{error}</Alert>
    {:else if response}
      {#if !results.length}
        <Note size="body">
          {scopeName ? m.search_nothing_found_in({ place: scopeName }) : m.search_nothing_found()}
          {#if response.plan.filters.length || response.plan.exact.length}{m.search_widen()}{/if}
          {#if scopeName && onEverywhere}<Button variant="link" onclick={onEverywhere}>{m.search_everywhere()}</Button>{/if}
        </Note>
      {:else}
        <Note live>{m.search_results({ count: response.total })}</Note>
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
          <List flush gap="sm">
            {#each results as result (result.id)}
              <li>
                <ListRow layout="stack" selected={result.id === selected} onclick={() => onSelect(result.id === selected ? null : result.id)}>
                  <span class="name">{result.filename}</span>
                  {#if result.folders.length}
                    <span class="folders">{result.folders.map((folder) => folder.path).join(", ")}</span>
                  {/if}
                  {#if result.passage}
                    <span class="passage">
                      {#each segments(result.passage) as part, at (at)}{#if part.mark}<mark>{part.text}</mark>{:else}{part.text}{/if}{/each}
                    </span>
                  {/if}
                </ListRow>
              </li>
            {/each}
          </List>
          {#if response.next_offset !== null}<LoadMore onMore={loadMore} loading={more} label={m.search_loading_more()} />{/if}
        {/if}
      {/if}
    {/if}
  {/if}
</div>

<style>
  .search-results { min-width: 0; display: grid; align-content: start; gap: 1.25rem; }
  .status { margin: 0; display: inline-flex; align-items: center; gap: .5rem; color: var(--color-muted); font-size: var(--type-small); }
  .plan { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }
  .plan-label {
    display: inline-flex;
    align-items: center;
    gap: .35rem;
    margin-right: .25rem;
    color: var(--color-muted);
    font-size: var(--type-small);
    font-weight: var(--weight-semibold);
  }
  .plan-label :global(svg) { color: var(--color-accent); }
  .notes { display: grid; gap: .25rem; }
  .name, .folders { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .name { font-weight: var(--weight-semibold); }
  .folders { color: var(--color-muted); }
  .passage {
    margin-top: .15rem;
    display: -webkit-box;
    overflow: hidden;
    line-height: 1.45;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
  }
  .passage mark { border-radius: var(--radius-xs); background: var(--color-accent-muted); color: inherit; }
</style>
