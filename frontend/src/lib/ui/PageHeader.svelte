<script lang="ts">
  import type { Snippet } from "svelte";
  import Breadcrumbs, { type Crumb } from "./Breadcrumbs.svelte";
  import PageTitle from "./PageTitle.svelte";

  type Props = {
    title: string;
    /** The path above the title; every page of a library shows it, so the title stays put. */
    crumbs: Crumb[];
    /** One line after the title, cut short if long; the whole text is its tooltip. */
    description?: string | null;
    /** Buttons at the end of the title row. */
    tools?: Snippet;
  };

  let { title, crumbs, description, tools }: Props = $props();
</script>

<header class="header">
  <Breadcrumbs items={crumbs} />
  <div class="title-row">
    <div class="title-line">
      <PageTitle text={title} truncate />
      {#if description}<p class="description" title={description}>{description}</p>{/if}
    </div>
    {#if tools}<div class="tools">{@render tools()}</div>{/if}
  </div>
</header>

<style>
  .header { display: grid; gap: .75rem; }
  .title-row { min-height: var(--control-lg); display: flex; align-items: center; justify-content: space-between; gap: 1rem; }
  .title-line { min-width: 0; flex: 1; display: flex; align-items: baseline; gap: 1rem; }
  .description { min-width: 0; flex: 1 1 0; margin: 0; overflow: hidden; color: var(--color-muted); text-overflow: ellipsis; white-space: nowrap; }
  .tools { display: flex; align-items: center; gap: .35rem; }
</style>
