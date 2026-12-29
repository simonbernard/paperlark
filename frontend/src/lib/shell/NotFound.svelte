<script lang="ts">
  import { ROOT_NAME } from "./navigation";

  let { onHome }: { onHome: () => void } = $props();
</script>

<div class="missing page">
  <h1 class="title">Nothing here</h1>
  <p>This folder doesn't exist, or it was renamed or moved.</p>
  <button class="link" onclick={onHome}>Go to {ROOT_NAME}</button>
</div>

<style>
  .missing { display: grid; justify-items: start; gap: .75rem; }
  .title { margin: 0; font-family: var(--font-heading); font-size: var(--type-heading); font-weight: 400; letter-spacing: -.035em; }
  p { margin: 0; color: var(--color-muted); }
  .link {
    padding: 0;
    border: none;
    border-radius: 4px;
    background: none;
    color: var(--color-accent);
    font: inherit;
    font-weight: 600;
    cursor: pointer;
  }
  .link:hover { text-decoration: underline; }
  .link:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  @media (forced-colors: active) { .link:focus-visible { outline: 2px solid; } }
</style>
