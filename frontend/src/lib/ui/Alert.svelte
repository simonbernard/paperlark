<script lang="ts">
  import type { Snippet } from "svelte";

  let { children }: { children: Snippet } = $props();
</script>

<p class="alert" role="alert">{@render children()}</p>

<style>
  .alert {
    margin: 0;
    padding: .75rem .9rem;
    border-radius: var(--radius-sm);
    background: var(--color-error-soft);
    color: var(--color-error);
    font-size: var(--type-small);
    line-height: 1.5;
  }
</style>
