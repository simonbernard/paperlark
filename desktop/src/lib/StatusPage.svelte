<script lang="ts">
  import FileText from "@lucide/svelte/icons/file-text";
  import Images from "@lucide/svelte/icons/images";
  import { listen } from "@tauri-apps/api/event";
  import { onMount } from "svelte";
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import { m } from "$frontend/paraglide/messages";
  import { loadSyncStatus, message, type Account, type SyncStatus } from "./core";
  import LibraryStatusCard from "./LibraryStatusCard.svelte";
  import Page from "./Page.svelte";

  let { account }: { account: Account } = $props();

  let status = $state<SyncStatus | null>(null);
  let error = $state("");

  onMount(() => {
    loadSyncStatus().then((loaded) => (status = loaded)).catch((caught) => (error = message(caught)));
    const unlisten = listen<SyncStatus>("sync-status", (event) => (status = event.payload));
    return () => void unlisten.then((stop) => stop());
  });

</script>

<Page title={m.desktop_nav_status()}>
  {#if !account.online}<Note tone="error">{m.desktop_offline()}</Note>{/if}
  {#if error}<Alert>{error}</Alert>{/if}
  <LibraryStatusCard label={m.desktop_search_documents()} icon={FileText} item={status?.documents} />
  <LibraryStatusCard label={m.desktop_search_photos()} icon={Images} item={status?.photos} />
  <Note size="caption">{m.desktop_sync_mirror_note()}</Note>
</Page>
