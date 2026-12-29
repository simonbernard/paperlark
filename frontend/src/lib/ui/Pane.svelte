<script lang="ts">
  import ArrowLeft from "@lucide/svelte/icons/arrow-left";
  import X from "@lucide/svelte/icons/x";
  import type { Snippet } from "svelte";

  type Props = {
    title: string;
    /** Names the pane for assistive technology, e.g. "Document details". */
    label: string;
    onClose: () => void;
    /** Replaces the title, e.g. with a field while renaming. */
    heading?: Snippet;
    /** Small buttons next to the title, e.g. rename; shown while the header is hovered or focused. */
    actions?: Snippet;
    children: Snippet;
  };

  let { title, label, onClose, heading, actions, children }: Props = $props();
</script>

<aside class="pane" aria-label={label}>
  <header class="header">
    <button class="icon back" aria-label="Back to the list" onclick={onClose}><ArrowLeft size={18} aria-hidden="true" /></button>
    {#if heading}
      <div class="heading">{@render heading()}</div>
    {:else}
      <h2 class="title">{title}</h2>
      {#if actions}<span class="actions">{@render actions()}</span>{/if}
    {/if}
    <button class="icon close" aria-label={`Close ${label.toLowerCase()}`} title="Close" onclick={onClose}><X size={18} aria-hidden="true" /></button>
  </header>
  {@render children()}
</aside>

<style>
  .pane { display: grid; align-content: start; gap: 1.4rem; padding: 1.5rem 1.75rem 2rem; }
  .header { display: flex; align-items: flex-start; gap: .5rem; }
  /* Only as wide as its text, so actions sit right after it; the close button keeps to the edge. */
  .title {
    min-width: 0;
    flex: 0 1 auto;
    margin: .2rem 0 0;
    font-family: var(--font-heading);
    font-size: 1.25rem;
    font-weight: 400;
    line-height: 1.3;
    letter-spacing: -.02em;
    overflow-wrap: anywhere;
  }
  .heading { min-width: 0; flex: 1; }
  .actions { display: flex; opacity: 0; transition: opacity .15s ease; }
  .header:hover .actions, .header:focus-within .actions { opacity: 1; }
  /* Touch screens have no hover, so the actions stay visible there. */
  @media (hover: none) { .actions { opacity: 1; } }
  .icon {
    width: 2rem;
    height: 2rem;
    display: grid;
    place-items: center;
    flex: none;
    padding: 0;
    border: none;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-muted);
    cursor: pointer;
  }
  .icon:hover { background: var(--color-background); color: var(--color-ink); }
  .icon:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .close { margin-left: auto; }
  .back { display: none; }
  /* On narrow screens the pane covers the list, so it gets a way back instead of a close button. */
  @media (max-width: 900px) {
    .back { display: grid; }
    .close { display: none; }
  }
  @media (forced-colors: active) { .icon:focus-visible { outline: 2px solid; } }
</style>
