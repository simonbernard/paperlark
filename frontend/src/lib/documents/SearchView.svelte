<script lang="ts">
  import { m } from "../../paraglide/messages";
  import type { Pane, SearchView } from "../shell/navigation";
  import Breadcrumbs from "../ui/Breadcrumbs.svelte";
  import SearchField from "../ui/SearchField.svelte";
  import SplitLayout from "../ui/SplitLayout.svelte";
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

{#snippet details()}
  {#if selected}<DocumentPane id={selected} onClose={() => onPane(null)} onChanged={() => (changes += 1)} />{/if}
{/snippet}

<SplitLayout pane={selected ? details : undefined}>
  <Breadcrumbs items={[{ key: "home", label: m.common_documents(), onclick: onClear }]} />
  <SearchField
    bind:value={query}
    label={m.documents_search_label()}
    placeholder={m.documents_search_placeholder()}
    compact
    onSearch={(q) => (q ? onSearch({ kind: "search", q }) : onClear())}
    {onClear}
  />
  <SearchResults q={view.q} {selected} onSelect={select} {changes} />
</SplitLayout>
