<script lang="ts">
  import FileText from "@lucide/svelte/icons/file-text";
  import Images from "@lucide/svelte/icons/images";
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import { m } from "$frontend/paraglide/messages";
  import type { Account } from "./core";
  import LibraryStatusCard from "./LibraryStatusCard.svelte";
  import Page from "./Page.svelte";
  import { sync } from "./sync.svelte";

  let { account, onShowAttention }: { account: Account; onShowAttention: () => void } = $props();
</script>

<Page title={m.desktop_nav_status()}>
  {#if !account.online}<Note tone="error">{m.desktop_offline()}</Note>{/if}
  {#if sync.error}<Alert>{sync.error}</Alert>{/if}
  <LibraryStatusCard label={m.desktop_search_documents()} icon={FileText} item={sync.status?.documents} onShow={onShowAttention} />
  <LibraryStatusCard label={m.desktop_search_photos()} icon={Images} item={sync.status?.photos} onShow={onShowAttention} />
</Page>
