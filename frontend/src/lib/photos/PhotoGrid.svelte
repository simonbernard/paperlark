<script module lang="ts">
  export type Tile = {
    id: string;
    name: string;
    /** The capture day, YYYY-MM-DD; groups the timeline by month. */
    day: string | null;
    /** False while Paperlark has not stored a preview yet. */
    preview: boolean;
  };
</script>

<script lang="ts">
  import CircleAlert from "@lucide/svelte/icons/circle-alert";
  import ImageIcon from "@lucide/svelte/icons/image";
  import Maximize from "@lucide/svelte/icons/maximize-2";
  import { tick } from "svelte";
  import { m } from "../../paraglide/messages";
  import { formatDate, formatMonth } from "../format";
  import IconButton from "../ui/IconButton.svelte";
  import LoadMore from "../ui/LoadMore.svelte";
  import Spinner from "../ui/Spinner.svelte";
  import { uploadStatus, type Upload } from "../uploads/uploads.svelte";
  import PhotoViewer from "./PhotoViewer.svelte";

  type Props = {
    items: Tile[];
    /** Uploads still processed, shown as placeholders before the photos. */
    pending?: Upload[];
    /** Groups the photos by month, as a timeline; search results keep their order instead. */
    timeline?: boolean;
    selected: string | null;
    selectedUpload?: string | null;
    onSelect: (id: string | null) => void;
    onUpload?: (id: string) => void;
    /** Asked for the next page once the end of the grid comes into view. */
    onMore?: () => void;
    hasMore?: boolean;
    loading?: boolean;
    /** The photo open in the full-screen viewer, which steps through these photos. */
    viewing?: string | null;
  };

  let {
    items, pending = [], timeline = true, selected, selectedUpload = null, onSelect, onUpload, onMore,
    hasMore = false, loading = false, viewing = $bindable(null),
  }: Props = $props();

  let grid = $state<HTMLElement>();

  // The viewer hands back where the user ended: an open pane follows, and focus returns to that photo.
  async function closeViewer() {
    const last = viewing;
    viewing = null;
    if (!last) return;
    if (selected && selected !== last) onSelect(last);
    await tick();
    const tile = grid?.querySelector<HTMLButtonElement>(`[data-photo="${last}"]`);
    tile?.focus();
    tile?.scrollIntoView({ block: "nearest" });
  }

  type Group = { key: string; label: string; tiles: Tile[] };

  const groups = $derived.by<Group[]>(() => {
    if (!timeline) return [{ key: "all", label: "", tiles: items }];
    const result: Group[] = [];
    for (const tile of items) {
      const key = tile.day?.slice(0, 7) ?? "undated";
      let group = result[result.length - 1];
      if (group?.key !== key) {
        group = { key, label: monthLabel(key), tiles: [] };
        result.push(group);
      }
      group.tiles.push(tile);
    }
    return result;
  });

  function monthLabel(key: string): string {
    return key === "undated" ? m.photos_grid_undated() : formatMonth(key);
  }

  function center(rect: DOMRect): number {
    return rect.left + rect.width / 2;
  }

  // Arrow keys move through the grid as laid out on screen; an open photo follows along.
  function step(event: KeyboardEvent) {
    if (!grid || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
    const tiles = [...grid.querySelectorAll<HTMLButtonElement>("[data-photo]")];
    const index = tiles.indexOf(document.activeElement as HTMLButtonElement);
    if (index < 0) return;
    event.preventDefault();
    let next = index;
    if (event.key === "ArrowLeft") next = Math.max(index - 1, 0);
    else if (event.key === "ArrowRight") next = Math.min(index + 1, tiles.length - 1);
    else {
      const from = tiles[index].getBoundingClientRect();
      const down = event.key === "ArrowDown";
      const rows = tiles
        .map((tile, at) => ({ at, rect: tile.getBoundingClientRect() }))
        .filter(({ rect }) => (down ? rect.top >= from.bottom - 1 : rect.bottom <= from.top + 1));
      if (!rows.length) return;
      const top = down ? Math.min(...rows.map(({ rect }) => rect.top)) : Math.max(...rows.map(({ rect }) => rect.top));
      const row = rows.filter(({ rect }) => Math.abs(rect.top - top) < 2);
      next = row.reduce((best, item) =>
        Math.abs(center(item.rect) - center(from)) < Math.abs(center(best.rect) - center(from)) ? item : best,
      ).at;
    }
    tiles[next].focus();
    tiles[next].scrollIntoView({ block: "nearest" });
    if (selected) onSelect(tiles[next].dataset.photo ?? null);
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="gallery" bind:this={grid} onkeydown={step}>
  {#if pending.length}
    <ul class="grid" aria-label={m.photos_grid_processing()}>
      {#each pending as upload (upload.upload_id)}
        <li>
          <button
            class={["tile", "upload", { failed: upload.state === "failed", selected: upload.upload_id === selectedUpload }]}
            title={`${upload.original_filename}: ${uploadStatus(upload)}`}
            onclick={() => onUpload?.(upload.upload_id)}
          >
            {#if upload.state === "failed"}<CircleAlert size={22} aria-hidden="true" />{:else}<Spinner size={22} />{/if}
            <span class="upload-name">{upload.original_filename}</span>
          </button>
        </li>
      {/each}
    </ul>
  {/if}

  {#each groups as group (group.key)}
    <section class="group" aria-label={group.label || m.common_photos()}>
      {#if group.label}<h2 class="month">{group.label}</h2>{/if}
      <ul class="grid">
        {#each group.tiles as tile (tile.id)}
          <li class="cell">
            <button
              class={["tile", { selected: tile.id === selected }]}
              data-photo={tile.id}
              aria-label={`${tile.name}${tile.day ? `, ${formatDate(tile.day)}` : ""}`}
              aria-current={tile.id === selected ? "true" : undefined}
              title={tile.name}
              onclick={() => onSelect(tile.id === selected ? null : tile.id)}
            >
              {#if tile.preview}
                <img src={`/api/documents/${tile.id}/preview`} alt="" loading="lazy" decoding="async" />
              {:else}
                <ImageIcon size={24} aria-hidden="true" />
              {/if}
            </button>
            <!-- A sibling of the tile, since buttons can't nest; it sits in the tile's corner. -->
            <span class="view">
              <IconButton label={m.photos_grid_view_full_screen({ name: tile.name })} tooltip={m.photos_grid_full_screen()} size="md" variant="overlay" onclick={() => (viewing = tile.id)}>
                <Maximize size={16} aria-hidden="true" />
              </IconButton>
            </span>
          </li>
        {/each}
      </ul>
    </section>
  {/each}

  {#if hasMore && onMore}<LoadMore {onMore} {loading} label={m.photos_grid_loading_more()} />{/if}
</div>

{#if viewing}
  <PhotoViewer items={items} id={viewing} {hasMore} {onMore} onStep={(id) => (viewing = id)} onClose={closeViewer} />
{/if}

<style>
  .gallery { display: grid; gap: 1.5rem; }
  .group { display: grid; gap: .6rem; }
  /* Month headings stay in view while their photos scroll past, as in a phone's gallery. */
  .month {
    position: sticky;
    top: 0;
    z-index: var(--z-sticky);
    margin: 0 -.5rem;
    padding: .5rem;
    background: color-mix(in srgb, var(--color-surface) 92%, transparent);
    backdrop-filter: blur(6px);
    font-size: var(--type-small);
    font-weight: var(--weight-bold);
  }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(16rem, 1fr)); gap: .3rem; }
  .cell { position: relative; }
  /* Shown on hover and keyboard focus; touch screens without hover always show it. */
  .view { position: absolute; top: .5rem; right: .5rem; display: grid; opacity: 0; transition: opacity var(--duration-fast) var(--ease); }
  .cell:hover .view, .cell:focus-within .view { opacity: 1; }
  @media (hover: none) { .view { opacity: 1; } }
  .tile {
    position: relative;
    width: 100%;
    aspect-ratio: 1;
    display: grid;
    place-items: center;
    overflow: hidden;
    padding: 0;
    border: none;
    border-radius: var(--radius-xs);
    background: var(--color-background);
    color: var(--color-muted);
    cursor: pointer;
  }
  .tile img { width: 100%; height: 100%; display: block; object-fit: cover; transition: filter var(--duration-medium) var(--ease); }
  .tile:hover img { filter: brightness(.92); }
  /* The open photo stands out by the accent glow, not a border. */
  .tile.selected { box-shadow: var(--shadow-focus); }
  .upload { align-content: center; gap: .4rem; padding: .5rem; font-family: var(--font-body); }
  .upload-name {
    max-width: 100%;
    overflow: hidden;
    font-size: var(--type-caption);
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .upload.failed { background: var(--color-error-soft); color: var(--color-error); }
  @media (prefers-reduced-motion: reduce) { .tile img { transition: none; } }
  @media (forced-colors: active) { .tile.selected { outline: 3px solid Highlight; } }
</style>
