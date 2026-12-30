<script lang="ts">
  import type { Snippet } from "svelte";

  type Props = {
    children: Snippet;
    onclick: () => void;
    /** The row whose details are open. */
    selected?: boolean;
    /** row: icon, name, and meta on one line; stack: lines below each other, e.g. a search result. */
    layout?: "row" | "stack";
    /** muted for items still on their way; error for failures. */
    tone?: "default" | "muted" | "error";
    title?: string;
  };

  let { children, onclick, selected = false, layout = "row", tone = "default", title }: Props = $props();
</script>

<!-- A selectable entry of a list in the main page; put it in an <li> of a <List>. -->
<button class={["row", layout, tone, { selected }]} aria-current={selected ? "true" : undefined} {title} {onclick}>
  {@render children()}
</button>

<style>
  .row {
    width: 100%;
    border: none;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--type-small);
    text-align: left;
    cursor: pointer;
  }
  .row:hover { background: var(--color-surface-muted); box-shadow: var(--shadow-sm); }
  .row.selected { background: var(--color-accent-soft); box-shadow: none; }
  .row:focus-visible { box-shadow: var(--shadow-focus); }
  .row > :global(svg) { flex: none; color: var(--color-muted); }
  .row:not(.stack) { min-height: 3.25rem; display: flex; align-items: center; gap: .85rem; padding: 0 var(--row-inset); }
  .stack { display: grid; gap: .2rem; padding: .8rem var(--row-inset); }
  .muted { color: var(--color-muted); }
  .error, .error > :global(svg) { color: var(--color-error); }
</style>
