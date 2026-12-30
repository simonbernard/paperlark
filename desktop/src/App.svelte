<script lang="ts">
  import { getVersion } from "@tauri-apps/api/app";
  import Logo from "$frontend/lib/ui/Logo.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import { m } from "$frontend/paraglide/messages";

  const version = getVersion();
</script>

<!-- Status window; sign-in, folder setup, and sync state come with the next steps. -->
<main>
  <Logo />
  <Note size="body">{m.desktop_not_connected()}</Note>
  {#await version then number}
    <Note size="caption">{m.desktop_version({ version: number })}</Note>
  {/await}
</main>

<style>
  main {
    display: grid;
    gap: 1rem;
    justify-items: start;
    padding: 2rem;
  }
</style>
