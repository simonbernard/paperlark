<script lang="ts">
  import type { Snippet } from "svelte";

  type Props = {
    title: string;
    children: Snippet;
  };

  let { title, children }: Props = $props();
</script>

<div class="settings page">
  <h1 class="title">{title}</h1>
  {@render children()}
</div>

<style>
  .settings { display: grid; gap: 2.5rem; }
  .title {
    margin: 0;
    font-family: var(--font-heading);
    font-size: var(--type-heading);
    font-weight: 400;
    letter-spacing: -.035em;
  }
</style>
