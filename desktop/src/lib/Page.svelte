<script lang="ts">
  import type { Snippet } from "svelte";

  let { title, children }: { title: string; children: Snippet } = $props();
</script>

<section class="page" aria-labelledby="page-title">
  <h1 id="page-title">{title}</h1>
  {@render children()}
</section>

<style>
  .page { display: grid; gap: 1.25rem; align-content: start; max-width: 42rem; }
  h1 {
    margin: 0;
    font-family: var(--font-heading);
    font-size: var(--type-heading);
    font-weight: var(--weight-regular);
    letter-spacing: var(--tracking-heading);
  }
</style>
