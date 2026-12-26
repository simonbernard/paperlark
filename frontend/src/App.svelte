<script lang="ts">
  import { onMount } from "svelte";
  import Documents from "./lib/Documents.svelte";
  import Media from "./lib/Media.svelte";
  import Settings from "./lib/Settings.svelte";
  import Uploads from "./lib/Uploads.svelte";

  const TABS = { documents: "Documents", media: "Media library", uploads: "Uploads", settings: "Settings" } as const;
  type Tab = keyof typeof TABS;

  let tab = $state<Tab>((location.hash.slice(1) as Tab) in TABS ? (location.hash.slice(1) as Tab) : "documents");
  let available = $state<boolean | null>(null);

  function choose(next: Tab) {
    tab = next;
    location.hash = next;
  }

  onMount(async () => {
    const response = await fetch("/api/settings");
    available = response.status !== 404;
  });
</script>

<main>
  <header>
    <h1>Paperlark</h1>
    <nav>
      {#each Object.entries(TABS) as [key, label] (key)}
        <button class={{ active: tab === key }} onclick={() => choose(key as Tab)}>{label}</button>
      {/each}
    </nav>
  </header>

  {#if available === false}
    <p>The API is disabled. Start the development Compose configuration to enable it.</p>
  {:else if available}
    {#if tab === "documents"}<Documents />
    {:else if tab === "media"}<Media />
    {:else if tab === "uploads"}<Uploads />
    {:else}<Settings />{/if}
  {/if}
</main>

<style>
  :global(body) { margin: 0; font-family: system-ui, sans-serif; color: #20252b; background: #f5f6f7; }
  :global(button) { padding: .35rem .7rem; cursor: pointer; }
  :global(button:disabled) { cursor: default; }
  main { max-width: 1300px; margin: auto; padding: 1.5rem; }
  header { display: flex; align-items: center; gap: 2rem; margin-bottom: 1.5rem; }
  header nav { display: flex; gap: .3rem; }
  header nav button { background: none; border: none; border-bottom: 2px solid transparent; }
  header nav button.active { border-bottom-color: #20252b; font-weight: 600; }
</style>
