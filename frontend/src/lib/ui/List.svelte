<script lang="ts">
  import type { Snippet } from "svelte";

  type Props = {
    children: Snippet;
    label?: string;
    /** Rows reach into the page margin by their padding, so their icons line up with the title. */
    flush?: boolean;
    gap?: "none" | "sm" | "md";
    onkeydown?: (event: KeyboardEvent) => void;
    ref?: HTMLUListElement;
  };

  let { children, label, flush = false, gap = "none", onkeydown, ref = $bindable() }: Props = $props();
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<ul bind:this={ref} class={["list", `gap-${gap}`, { flush }]} aria-label={label} {onkeydown}>{@render children()}</ul>

<style>
  .list { min-width: 0; display: grid; }
  .flush { margin-inline: calc(-1 * var(--row-inset)); }
  .gap-sm { gap: .25rem; }
  .gap-md { gap: .5rem; }
</style>
