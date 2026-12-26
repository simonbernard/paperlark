<script lang="ts">
  import { onMount } from "svelte";
  import { message, request, send } from "./api";

  type FilingSettings = { settings: { language: string; profile: string }; saved: boolean; languages: string[] };

  let filing = $state<FilingSettings | null>(null);
  let language = $state("de");
  let profile = $state("");
  let status = $state<string | null>(null);
  let dirty = $derived(!filing?.saved || filing.settings.language !== language || filing.settings.profile !== profile);

  function apply(result: FilingSettings) {
    filing = result;
    language = result.settings.language;
    profile = result.settings.profile;
  }

  async function save() {
    status = null;
    try {
      apply(await send<FilingSettings>("/api/settings", "PUT", { language, profile }));
    } catch (caught) {
      status = message(caught);
    }
  }

  onMount(async () => {
    try {
      apply(await request<FilingSettings>("/api/settings"));
    } catch (caught) {
      status = message(caught);
    }
  });
</script>

{#if filing}
  <form onsubmit={(event) => { event.preventDefault(); void save(); }}>
    <label>
      Language of file names, tags, and match reasons
      <select bind:value={language}>
        {#each filing.languages as item (item)}<option value={item}>{item}</option>{/each}
      </select>
    </label>
    <label>
      About us (whose archive this is; helps the model pick the right partner)
      <textarea rows="3" maxlength="4000" bind:value={profile}></textarea>
    </label>
    <p>
      <button type="submit">Save</button>
      <span class={status ? "error" : ""}>{status ?? (dirty ? "Unsaved changes." : "Saved.")}</span>
    </p>
  </form>
{:else if status}
  <p class="error">{status}</p>
{:else}
  <p>Loading settings…</p>
{/if}

<style>
  form { display: grid; gap: .75rem; max-width: 40rem; }
  label { display: grid; gap: .4rem; }
  textarea { width: 100%; font-family: ui-monospace, monospace; font-size: .85rem; }
  .error { color: #a12525; }
</style>
