<script module lang="ts">
  /** A place above the page shown; without `onclick`, a heading that leads nowhere, e.g. "Settings". */
  export type Crumb = { key: string; label: string; onclick?: () => void };
</script>

<script lang="ts">
  import ChevronRight from "@lucide/svelte/icons/chevron-right";
  import { m } from "../../paraglide/messages";

  let { items, label }: { items: Crumb[]; label?: string } = $props();
</script>

<nav class="trail" aria-label={label ?? m.ui_breadcrumbs_label()}>
  <!-- The trail ends with a separator: the page's title below continues it. -->
  {#each items as crumb (crumb.key)}
    {#if crumb.onclick}
      <button class="crumb" onclick={crumb.onclick}>{crumb.label}</button>
    {:else}
      <span class="crumb">{crumb.label}</span>
    {/if}
    <ChevronRight size={14} aria-hidden="true" />
  {/each}
</nav>

<style>
  /* Pulled left by the crumbs' padding, so the first crumb's text lines up with the title. */
  .trail { margin-left: -.3rem; display: flex; flex-wrap: wrap; align-items: center; gap: .25rem; color: var(--color-muted); }
  .crumb {
    padding: .15rem .3rem;
    border: none;
    border-radius: var(--radius-xs);
    background: none;
    color: var(--color-muted);
    font-family: var(--font-body);
    font-size: var(--type-small);
  }
  button.crumb { cursor: pointer; }
  button.crumb:hover { color: var(--color-accent); }
</style>
