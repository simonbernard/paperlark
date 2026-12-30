<script module lang="ts">
  import type { DocumentDetail } from "$frontend/lib/api";
  import { loadDocument } from "./core";

  type Info = DocumentDetail | null;

  // Details seen in this session; going back and forth through results needs no new request.
  const cache = new Map<string, Promise<Info>>();

  function load(id: string): Promise<Info> {
    let loaded = cache.get(id);
    if (!loaded) {
      loaded = loadDocument(id).catch(() => null);
      cache.set(id, loaded);
    }
    return loaded;
  }
</script>

<script lang="ts">
  import Calendar from "@lucide/svelte/icons/calendar";
  import Folder from "@lucide/svelte/icons/folder";
  import { factLabel, factValue } from "$frontend/lib/facts";
  import { formatDate } from "$frontend/lib/format";
  import Chip from "$frontend/lib/ui/Chip.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import Spinner from "$frontend/lib/ui/Spinner.svelte";
  import { m } from "$frontend/paraglide/messages";

  // Waits while the arrow keys run through the results, then loads the one that stays chosen.
  const DELAY_MS = 90;

  // What the grid's tile doesn't show: when and where it was taken, its folder, facts, and tags.
  let { id }: { id: string } = $props();
  let shown = $state<{ id: string; info: Info } | null>(null);

  $effect(() => {
    const current = id;
    const timer = setTimeout(() => {
      void load(current).then((info) => {
        if (current === id) shown = { id: current, info };
      });
    }, DELAY_MS);
    return () => clearTimeout(timer);
  });

  const info = $derived(shown?.id === id ? shown.info : undefined);
  const folder = $derived(
    info?.memberships.find((item) => !item.trashed && item.kind !== "rejected")?.path ?? null,
  );
</script>

<div class="info">
  {#if info === undefined}
    <div class="placeholder"><Spinner size={18} /></div>
  {:else if info === null}
    <div class="placeholder"><Note>{m.desktop_photo_info_failed()}</Note></div>
  {:else}
    <ul class="lines">
      {#if info.taken_on}
        <li><Calendar size={14} aria-hidden="true" />{m.documents_pane_taken({ date: formatDate(info.taken_on, "long") })}</li>
      {/if}
      {#if folder}
        <li><Folder size={14} aria-hidden="true" />{folder.split("/").filter(Boolean).join(" / ")}</li>
      {/if}
    </ul>
    {#if info.facts.length}
      <dl class="facts">
        {#each info.facts as fact (fact.key)}
          <dt>{factLabel(fact)}</dt>
          <dd>{factValue(fact)}</dd>
        {/each}
      </dl>
    {/if}
    {#if info.tags.length}
      <ul class="tags" aria-label={m.documents_pane_tags()}>
        {#each info.tags as tag (tag)}<li><Chip>{tag}</Chip></li>{/each}
      </ul>
    {/if}
  {/if}
</div>

<style>
  .info {
    height: 100%;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: .9rem;
    padding: .25rem 1rem 1rem;
    overflow: auto;
    font-size: var(--type-small);
  }
  .placeholder { flex: 1; display: grid; place-items: center; }
  .lines, .tags { margin: 0; padding: 0; list-style: none; }
  .lines { display: grid; gap: .35rem; color: var(--color-muted); }
  .lines li { display: flex; align-items: center; gap: .45rem; }
  .facts { display: grid; grid-template-columns: auto 1fr; gap: .4rem .9rem; margin: 0; }
  .facts dt { color: var(--color-muted); }
  .facts dd { margin: 0; overflow-wrap: anywhere; }
  .tags { display: flex; flex-wrap: wrap; gap: .3rem; }
</style>
