<script lang="ts">
  import { disable, enable, isEnabled } from "@tauri-apps/plugin-autostart";
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import { m } from "$frontend/paraglide/messages";
  import Page from "./Page.svelte";
  import Switch from "./Switch.svelte";

  let autostart = $state(false);
  let ready = $state(false);
  let error = $state("");

  isEnabled()
    .then((enabled) => (autostart = enabled))
    .catch(() => (error = m.desktop_autostart_failed()))
    .finally(() => (ready = true));

  async function change(checked: boolean) {
    error = "";
    try {
      await (checked ? enable() : disable());
      autostart = await isEnabled();
    } catch {
      error = m.desktop_autostart_failed();
    }
  }
</script>

<Page title={m.desktop_nav_general()}>
  {#if error}<Alert>{error}</Alert>{/if}
  <Switch
    label={m.desktop_autostart()} hint={m.desktop_autostart_hint()}
    checked={autostart} disabled={!ready} onchange={change}
  />
</Page>
