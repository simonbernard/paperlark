<script lang="ts">
  import ChevronLeft from "@lucide/svelte/icons/chevron-left";
  import ChevronRight from "@lucide/svelte/icons/chevron-right";
  import ImageIcon from "@lucide/svelte/icons/image";
  import LoaderCircle from "@lucide/svelte/icons/loader-circle";
  import Pause from "@lucide/svelte/icons/pause";
  import Play from "@lucide/svelte/icons/play";
  import X from "@lucide/svelte/icons/x";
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

  let playing = $state(false);
  let closeButton = $state<HTMLButtonElement>();
  const index = $derived(items.findIndex((item) => item.id === id));
  const current = $derived(items[index]);
  const atEnd = $derived(index === items.length - 1);

  function day(value: string | null): string {
    if (!value) return "";
    return new Date(value + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
  }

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

<div class="viewer" role="dialog" aria-modal="true" aria-label="Photo viewer">
  <div class="bar">
    <span class="caption">
      {#if current}
        <span class="name">{current.name}</span>
        {#if current.day}<span class="meta">{day(current.day)}</span>{/if}
      {/if}
      <span class="meta">{index + 1} / {items.length}{hasMore ? "+" : ""}</span>
    </span>
    <div class="controls">
      <button class="control" aria-label={playing ? "Pause slideshow" : "Play slideshow"} title={playing ? "Pause (Space)" : "Slideshow (Space)"} onclick={() => (playing = !playing)}>
        {#if playing}<Pause size={20} aria-hidden="true" />{:else}<Play size={20} aria-hidden="true" />{/if}
      </button>
      <button bind:this={closeButton} class="control" aria-label="Close viewer" title="Close (Esc)" onclick={onClose}>
        <X size={22} aria-hidden="true" />
      </button>
    </div>
  </div>

  <div class="stage">
    {#if current?.preview}
      {#key current.id}<img src={`/api/documents/${current.id}/preview`} alt={current.name} />{/key}
    {:else if current}
      <div class="empty"><ImageIcon size={48} aria-hidden="true" /><span>No preview yet</span></div>
    {:else}
      <LoaderCircle class="spin" size={28} aria-label="Loading" />
    {/if}
  </div>

  <button class="nav previous" aria-label="Previous photo" title="Previous (←)" disabled={index <= 0} onclick={() => step(-1)}>
    <ChevronLeft size={32} aria-hidden="true" />
  </button>
  <button class="nav next" aria-label="Next photo" title="Next (→)" disabled={atEnd} onclick={() => step(1)}>
    {#if atEnd && hasMore}<LoaderCircle class="spin" size={28} aria-hidden="true" />{:else}<ChevronRight size={32} aria-hidden="true" />{/if}
  </button>
</div>

<style>
  .viewer {
    position: fixed;
    inset: 0;
    z-index: 100;
    display: grid;
    grid-template-rows: auto minmax(0, 1fr);
    background: var(--color-background);
    color: var(--color-ink);
  }
  .bar {
    z-index: 1;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    padding: .75rem 1rem .75rem 1.5rem;
  }
  .caption { min-width: 0; display: flex; align-items: baseline; gap: .9rem; font-size: var(--type-small); }
  .name { min-width: 0; overflow: hidden; font-weight: 650; text-overflow: ellipsis; white-space: nowrap; }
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
    animation: appear .2s ease;
  }
  .empty { display: grid; justify-items: center; gap: .5rem; color: var(--color-muted); }
  .control, .nav {
    display: grid;
    place-items: center;
    padding: 0;
    border: none;
    border-radius: 999px;
    background: transparent;
    color: inherit;
    cursor: pointer;
  }
  .control { width: 2.5rem; height: 2.5rem; }
  .control:hover, .nav:hover:not(:disabled) { background: var(--color-surface); box-shadow: var(--shadow-sm); }
  .nav { position: absolute; top: 50%; width: 3.25rem; height: 3.25rem; transform: translateY(-50%); }
  .nav:disabled { opacity: .25; cursor: default; }
  .previous { left: .75rem; }
  .next { right: .75rem; }
  .control:focus-visible, .nav:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .viewer :global(.spin) { animation: spin 1.2s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @keyframes appear { from { opacity: 0; } }
  @media (prefers-reduced-motion: reduce) {
    .viewer :global(.spin), .stage img { animation: none; }
  }
  @media (max-width: 640px) {
    .stage { --side: 0rem; --bottom: 1rem; }
    .nav { background: var(--color-surface); box-shadow: var(--shadow-sm); }
  }
  @media (forced-colors: active) {
    .control:focus-visible, .nav:focus-visible { outline: 2px solid; }
  }
</style>
