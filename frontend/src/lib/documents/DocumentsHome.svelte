<script lang="ts">
  import { m } from "../../paraglide/messages";
  import BrandMark from "../ui/BrandMark.svelte";
  import Button from "../ui/Button.svelte";
  import Note from "../ui/Note.svelte";
  import SearchField from "../ui/SearchField.svelte";

  let { onUpload, onSearch }: { onUpload: () => void; onSearch: (query: string) => void } = $props();

  let query = $state("");
</script>

<div class="home">
  <div class="search">
    <div class="brand"><BrandMark size="7rem" /></div>
    <SearchField
      bind:value={query}
      label={m.documents_home_search()}
      placeholder={m.documents_search_placeholder()}
      onSearch={(q) => q && onSearch(q)}
    />
    <div class="hint"><Note>{m.documents_home_upload_before()} <Button variant="link" onclick={onUpload}>{m.documents_home_upload_link()}</Button> {m.documents_home_upload_after()}</Note></div>
  </div>
</div>

<style>
  .home {
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 2rem var(--page-gutter) 18vh;
  }
  .search { width: 100%; max-width: 44rem; display: grid; gap: 1rem; }
  .brand { justify-self: center; margin-bottom: 1.5rem; filter: drop-shadow(0 16px 32px #c2410c40); }
  .hint { text-align: center; }
</style>
