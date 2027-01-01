<script lang="ts">
  import type { Snippet } from "svelte";

  type Props = {
    /** The page: header and list. */
    children: Snippet;
    /** The details beside the list, e.g. of the selected document; none closes the column. */
    pane?: Snippet;
    /** wide for galleries, which use the width a list of documents leaves empty. */
    width?: "default" | "wide";
  };

  let { children, pane, width = "default" }: Props = $props();
</script>

<div class={["layout", { "with-pane": pane }]}>
  <div class={["content", "page", width]}>{@render children()}</div>
  {#if pane}<div class="pane quiet-scroll">{@render pane()}</div>{/if}
</div>

<style>
  .layout { min-height: 100%; display: grid; grid-template-columns: minmax(0, 1fr); }
  .with-pane { grid-template-columns: minmax(0, 1fr) clamp(24rem, 40%, 48rem); }
  /* Lists inside adapt to the width left beside the pane with container queries. */
  .content { min-width: 0; display: grid; align-content: start; gap: 1.5rem; container: content / inline-size; }
  .wide { --page-width: var(--page-width-wide); }
  /* A panel as tall as the content card (the window minus its margins), so only it scrolls;
     the shadow on its left edge sets it apart from the list. */
  .pane {
    position: sticky;
    top: 0;
    align-self: start;
    height: calc(100vh - 1.5rem);
    overflow-y: auto;
    background: var(--color-surface);
    box-shadow: var(--shadow-side);
  }
  /* Narrow screens: the details cover the list instead of sitting next to it. */
  @media (max-width: 900px) {
    .with-pane { grid-template-columns: minmax(0, 1fr); }
    /* stretch: browsers align fixed boxes too, and start would size it to its content. */
    .pane { position: fixed; inset: 0; z-index: var(--z-pane); align-self: stretch; height: auto; box-shadow: none; }
  }
</style>
