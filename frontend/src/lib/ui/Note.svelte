<script lang="ts">
  import type { Snippet } from "svelte";

  type Props = {
    children: Snippet;
    /** small by default; body for a page's empty state; caption for fine print. */
    size?: "body" | "small" | "caption";
    /** error for problems that don't need an alert, e.g. a list that could not load. */
    tone?: "muted" | "error";
    /** Announced when it changes, e.g. a result count. */
    live?: boolean;
  };

  let { children, size = "small", tone = "muted", live = false }: Props = $props();
</script>

<!-- Quiet text: empty states, hints, and explanations beside the content. -->
<p class={["note", size, tone]} aria-live={live ? "polite" : undefined}>{@render children()}</p>

<style>
  .note { margin: 0; line-height: 1.5; }
  .body { font-size: var(--type-body); }
  .small { font-size: var(--type-small); }
  .caption { font-size: var(--type-caption); line-height: 1.4; }
  .muted { color: var(--color-muted); }
  .error { color: var(--color-error); }
</style>
