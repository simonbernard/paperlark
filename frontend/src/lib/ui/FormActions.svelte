<script lang="ts">
  import type { Snippet } from "svelte";

  type Props = {
    /** The buttons, the main action last. */
    children: Snippet;
    /** A short note about the last action, e.g. "Saved."; shown left of the buttons. */
    status?: string;
  };

  let { children, status = "" }: Props = $props();
</script>

<!-- Every form ends with its buttons on the right, under the fields. -->
<div class="actions">
  <p class="status" aria-live="polite">{status}</p>
  <div class="buttons">{@render children()}</div>
</div>

<style>
  .actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: .5rem 1rem; }
  .status { min-width: 0; flex: 1; margin: 0; color: var(--color-muted); font-size: var(--type-small); }
  .status:empty { display: none; }
  .buttons { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: .5rem; margin-left: auto; }
</style>
