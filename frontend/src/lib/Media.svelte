<script lang="ts">
  import { onMount } from "svelte";
  import { message, request, type DocumentItem } from "./api";

  type Page = { items: DocumentItem[]; next: string | null };
  type Month = { month: string; count: number };

  let photos = $state<DocumentItem[]>([]);
  let next = $state<string | null>(null);
  let months = $state<Month[]>([]);
  let error = $state<string | null>(null);
  let open = $state<number | null>(null);
  let loading = $state(false);

  const groups = $derived(
    photos.reduce<{ month: string; items: { photo: DocumentItem; index: number }[] }[]>(
      (result, photo, index) => {
        const month = (photo.taken_on ?? "").slice(0, 7);
        const last = result[result.length - 1];
        if (last?.month === month) last.items.push({ photo, index });
        else result.push({ month, items: [{ photo, index }] });
        return result;
      },
      [],
    ),
  );

  function label(month: string): string {
    const [year, number] = month.split("-").map(Number);
    return new Date(year, number - 1, 1).toLocaleDateString(undefined, { month: "long", year: "numeric" });
  }

  async function load(more = false) {
    loading = true;
    error = null;
    try {
      const url = more && next ? `/api/media?after=${encodeURIComponent(next)}` : "/api/media";
      const page = await request<Page>(url);
      photos = more ? [...photos, ...page.items] : page.items;
      next = page.next;
      if (!more) months = await request<Month[]>("/api/media/months");
    } catch (caught) {
      error = message(caught);
    } finally {
      loading = false;
    }
  }

  function step(delta: number) {
    if (open === null) return;
    open = Math.min(Math.max(open + delta, 0), photos.length - 1);
    if (open >= photos.length - 3 && next && !loading) void load(true);
  }

  function keys(event: KeyboardEvent) {
    if (open === null) return;
    if (event.key === "ArrowRight") step(1);
    if (event.key === "ArrowLeft") step(-1);
    if (event.key === "Escape") open = null;
  }

  onMount(() => void load());
</script>

<svelte:window onkeydown={keys} />

{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if months.length}
  <p class="timeline">
    {#each months as month (month.month)}<span>{label(month.month)} ({month.count})</span>{/each}
  </p>
{/if}
{#if !photos.length && !loading}<p>No photos yet.</p>{/if}
{#each groups as group (group.month)}
  <h3>{label(group.month)}</h3>
  <div class="grid">
    {#each group.items as { photo, index } (photo.id)}
      <button onclick={() => (open = index)} title={photo.name}>
        {#if photo.preview_path}
          <img src={`/api/documents/${photo.id}/preview`} alt={photo.name} loading="lazy" />
        {:else}
          <span>{photo.name}</span>
        {/if}
      </button>
    {/each}
  </div>
{/each}
{#if next}<button onclick={() => load(true)} disabled={loading}>{loading ? "Loading…" : "Load more"}</button>{/if}

{#if open !== null && photos[open]}
  <div class="viewer" role="dialog" aria-label={photos[open].name}>
    <button class="close" onclick={() => (open = null)}>×</button>
    <button class="previous" onclick={() => step(-1)} disabled={open === 0}>‹</button>
    <figure>
      <img src={`/api/documents/${photos[open].id}/preview`} alt={photos[open].name} />
      <figcaption>
        {photos[open].name} · {photos[open].taken_on}
        · <a href={`/api/documents/${photos[open].id}/download`}>Original</a>
      </figcaption>
    </figure>
    <button class="next" onclick={() => step(1)} disabled={open === photos.length - 1}>›</button>
  </div>
{/if}

<style>
  .timeline { display: flex; flex-wrap: wrap; gap: .3rem .9rem; color: #69737d; font-size: .9rem; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(9rem, 1fr)); gap: .3rem; }
  .grid button { padding: 0; border: none; background: #e4e9ee; aspect-ratio: 1; cursor: pointer; overflow: hidden; }
  .grid img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .viewer { position: fixed; inset: 0; background: rgba(0, 0, 0, .9); display: flex; align-items: center; justify-content: center; z-index: 10; }
  .viewer figure { margin: 0; text-align: center; color: white; }
  .viewer img { max-width: 85vw; max-height: 85vh; }
  .viewer a { color: white; }
  .viewer button { background: none; border: none; color: white; font-size: 3rem; cursor: pointer; padding: 1rem; }
  .viewer button:disabled { opacity: .2; }
  .close { position: absolute; top: .5rem; right: 1rem; }
  .error { color: #a12525; }
</style>
