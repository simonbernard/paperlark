<script lang="ts">
  import SearchField from "../ui/SearchField.svelte";

  let { onUpload, onSearch }: { onUpload: () => void; onSearch: (query: string) => void } = $props();

  let query = $state("");
</script>

<div class="home">
  <div class="search">
    <SearchField
      bind:value={query}
      label="Search documents"
      placeholder={'Search your documents – "in quotes" for exact words'}
      onSearch={(q) => q && onSearch(q)}
    />
    <p class="hint">or <button class="link" onclick={onUpload}>upload files</button> to the Inbox</p>
  </div>
</div>

<style>
  .home {
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 2rem clamp(1.5rem, 4vw, 3rem) 18vh;
  }
  .search { width: 100%; max-width: 44rem; display: grid; gap: 1rem; }
  .hint { margin: 0; color: var(--color-muted); font-size: var(--type-small); text-align: center; }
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
