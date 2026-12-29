<script lang="ts">
  import type { Snippet } from "svelte";

  type Props = { heading: string; children: Snippet };

  let { heading, children }: Props = $props();
  const id = $props.id();
</script>

<section class="section" aria-labelledby={id}>
  <h2 class="heading" {id}>{heading}</h2>
  {@render children()}
</section>

<style>
  .section { display: grid; gap: 1rem; }
  .heading {
    margin: 0;
    color: var(--color-muted);
    font-size: var(--type-caption);
    font-weight: 700;
    letter-spacing: .14em;
    text-transform: uppercase;
  }
</style>
