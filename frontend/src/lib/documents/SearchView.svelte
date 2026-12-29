<script lang="ts">
  import type { Pane, SearchView } from "../shell/navigation";
  import SearchField from "../ui/SearchField.svelte";
  import DocumentPane from "./DocumentPane.svelte";
  import SearchResults from "./SearchResults.svelte";

  type Props = {
    view: SearchView;
    pane: Pane | null;
    onSearch: (view: SearchView) => void;
    /** Ends the search, e.g. back to the home page. */
    onClear: () => void;
    onPane: (pane: Pane | null, replace?: boolean) => void;
  };

  let { view, pane, onSearch, onClear, onPane }: Props = $props();

  let query = $state("");
  let changes = $state(0);
  const selected = $derived(pane?.kind === "document" ? pane.id : null);

  $effect(() => {
    query = view.q;
  });

  // Stepping from one result to the next replaces the history entry.
  function select(id: string | null) {
    onPane(id ? { kind: "document", id } : null, pane?.kind === "document" && id !== null);
  }
</script>

<div class={["layout", { "with-pane": selected }]}>
  <div class="view page">
    <SearchField
      bind:value={query}
      label="Search"
      placeholder={'Search your documents – "in quotes" for exact words'}
      compact
      onSearch={(q) => (q ? onSearch({ kind: "search", q }) : onClear())}
      {onClear}
    />
    <SearchResults q={view.q} {selected} onSelect={select} {changes} />
  </div>
  {#if selected}
    <div class="pane quiet-scroll">
      <DocumentPane id={selected} onClose={() => onPane(null)} onChanged={() => (changes += 1)} />
    </div>
  {/if}
</div>

<style>
  .layout { min-height: 100%; display: grid; grid-template-columns: minmax(0, 1fr); }
  .with-pane { grid-template-columns: minmax(0, 1fr) clamp(24rem, 40%, 48rem); }
  .view { min-width: 0; display: grid; align-content: start; gap: 1.25rem; }
  .pane {
    position: sticky;
    top: 0;
    align-self: start;
    height: calc(100vh - 1.5rem);
    overflow-y: auto;
    background: var(--color-surface);
    box-shadow: var(--shadow-side);
  }
  @media (max-width: 900px) {
    .with-pane { grid-template-columns: minmax(0, 1fr); }
    .pane { position: fixed; inset: 0; z-index: 30; height: auto; box-shadow: none; }
  }
</style>
