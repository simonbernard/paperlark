<script lang="ts">
  import ChevronLeft from "@lucide/svelte/icons/chevron-left";
  import ChevronRight from "@lucide/svelte/icons/chevron-right";
  import ImageIcon from "@lucide/svelte/icons/image";
  import Pause from "@lucide/svelte/icons/pause";
  import Play from "@lucide/svelte/icons/play";
  import X from "@lucide/svelte/icons/x";
  import { MediaQuery } from "svelte/reactivity";
  import { m } from "../../paraglide/messages";
  import { formatDate } from "../format";
  import IconButton from "../ui/IconButton.svelte";
  import Spinner from "../ui/Spinner.svelte";
  import type { Tile } from "./PhotoGrid.svelte";

  type Props = {
    /** The photos the user is looking at, in their order: a timeline, a folder, or search results. */
    items: Tile[];
    /** The photo shown. */
    id: string;
    /** Whether the list has more pages to load. */
    hasMore?: boolean;
    onMore?: () => void;
    onStep: (id: string) => void;
    onClose: () => void;
  };

  let { items, id, hasMore = false, onMore, onStep, onClose }: Props = $props();

  // How long each photo shows in the slideshow.
  const SLIDE_MS = 4000;

  // On phones the photo takes the whole width, so the arrows sit on it, lifted.
  const phone = new MediaQuery("max-width: 640px");
  let playing = $state(false);
  let closeButton = $state<HTMLButtonElement | null>(null);
  const index = $derived(items.findIndex((item) => item.id === id));
  const current = $derived(items[index]);
  const atEnd = $derived(index === items.length - 1);

  function step(by: number) {
    const next = items[index + by];
    if (next) onStep(next.id);
  }

  // The next page loads a few photos before the end, so stepping on never waits long.
  $effect(() => {
    if (hasMore && onMore && index >= items.length - 5) onMore();
  });

  // The slideshow moves on after a while; at the end of a list still loading, it moves on once
  // the next page arrives, and at the very end it stops.
  $effect(() => {
    if (!playing) return;
    // Each photo shown, and each page arriving at the end, starts the wait anew.
    void id;
    void items.length;
    if (atEnd && !hasMore) {
      playing = false;
      return;
    }
    const timer = setTimeout(() => step(1), SLIDE_MS);
    return () => clearTimeout(timer);
  });

  // The neighbours load ahead, so stepping shows them at once.
  $effect(() => {
    for (const neighbour of [items[index - 1], items[index + 1]]) {
      if (neighbour?.preview) new Image().src = `/api/documents/${neighbour.id}/preview`;
    }
  });

  $effect(() => {
    closeButton?.focus();
  });

  function keydown(event: KeyboardEvent) {
    if (event.key === "Escape") onClose();
    else if (event.key === "ArrowLeft") step(-1);
    else if (event.key === "ArrowRight") step(1);
    else if (event.key === " ") playing = !playing;
    else return;
    event.preventDefault();
  }
</script>

<svelte:window onkeydown={keydown} />

<div class="viewer" role="dialog" aria-modal="true" aria-label={m.photos_viewer_label()}>
  <div class="bar">
    <span class="caption">
      {#if current}
        <span class="name">{current.name}</span>
        {#if current.day}<span class="meta">{formatDate(current.day, "long")}</span>{/if}
      {/if}
      <span class="meta">{index + 1} / {items.length}{hasMore ? "+" : ""}</span>
    </span>
    <div class="controls">
      <IconButton label={playing ? m.photos_viewer_pause() : m.photos_viewer_play()} tooltip={playing ? m.photos_viewer_pause_tooltip() : m.photos_viewer_play_tooltip()} onclick={() => (playing = !playing)}>
        {#if playing}<Pause size={20} aria-hidden="true" />{:else}<Play size={20} aria-hidden="true" />{/if}
      </IconButton>
      <IconButton bind:ref={closeButton} label={m.photos_viewer_close()} tooltip={m.photos_viewer_close_tooltip()} onclick={onClose}>
        <X size={22} aria-hidden="true" />
      </IconButton>
    </div>
  </div>

  <div class="stage">
    {#if current?.preview}
      {#key current.id}<img src={`/api/documents/${current.id}/preview`} alt={current.name} />{/key}
    {:else if current}
      <div class="empty"><ImageIcon size={48} aria-hidden="true" /><span>{m.photos_viewer_no_preview()}</span></div>
    {:else}
      <Spinner size={28} label={m.photos_viewer_loading()} />
    {/if}
  </div>

  <span class="nav previous">
    <IconButton label={m.photos_viewer_previous()} tooltip={m.photos_viewer_previous_tooltip()} size="xl" variant={phone.current ? "floating" : "raised"} disabled={index <= 0} onclick={() => step(-1)}>
      <ChevronLeft size={32} aria-hidden="true" />
    </IconButton>
  </span>
  <span class="nav next">
    <IconButton label={m.photos_viewer_next()} tooltip={m.photos_viewer_next_tooltip()} size="xl" variant={phone.current ? "floating" : "raised"} disabled={atEnd} onclick={() => step(1)}>
      {#if atEnd && hasMore}<Spinner size={28} />{:else}<ChevronRight size={32} aria-hidden="true" />{/if}
    </IconButton>
  </span>
</div>

<style>
  .viewer {
    position: fixed;
    inset: 0;
    z-index: var(--z-viewer);
    display: grid;
    grid-template-rows: auto minmax(0, 1fr);
    background: var(--color-background);
    color: var(--color-ink);
  }
  .bar {
    z-index: var(--z-sticky);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    padding: .75rem 1rem .75rem 1.5rem;
  }
  .caption { min-width: 0; display: flex; align-items: baseline; gap: .9rem; font-size: var(--type-small); }
  .name { min-width: 0; overflow: hidden; font-weight: var(--weight-semibold); text-overflow: ellipsis; white-space: nowrap; }
  .meta { flex: none; color: var(--color-muted); font-variant-numeric: tabular-nums; }
  .controls { display: flex; gap: .25rem; }
  .stage { --side: 4.5rem; --bottom: 1.5rem; position: relative; min-height: 0; display: grid; place-items: center; }
  /* The photo fills the stage at its own proportions, also when its preview is smaller;
     the sides stay free for the arrows. */
  .stage img {
    position: absolute;
    top: 0;
    left: var(--side);
    width: calc(100% - 2 * var(--side));
    height: calc(100% - var(--bottom));
    display: block;
    object-fit: contain;
    animation: appear var(--duration-medium) var(--ease);
  }
  .empty { display: grid; justify-items: center; gap: .5rem; color: var(--color-muted); }
  .nav { position: absolute; top: 50%; display: grid; transform: translateY(-50%); }
  .previous { left: .75rem; }
  .next { right: .75rem; }
  @keyframes appear { from { opacity: 0; } }
  @media (prefers-reduced-motion: reduce) { .stage img { animation: none; } }
  @media (max-width: 640px) { .stage { --side: 0rem; --bottom: 1rem; } }
</style>
