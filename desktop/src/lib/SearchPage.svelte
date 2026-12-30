<script lang="ts">
  import Keyboard from "@lucide/svelte/icons/keyboard";
  import { tick } from "svelte";
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import Button from "$frontend/lib/ui/Button.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import { m } from "$frontend/paraglide/messages";
  import { loadShortcut, message, setShortcut, type Shortcut } from "./core";
  import Page from "./Page.svelte";
  import { display, fromEvent, keys } from "./shortcut";

  const DEFAULT = "Alt+Space";

  let current = $state<Shortcut | null>(null);
  let recording = $state(false);
  let saving = $state(false);
  let error = $state("");
  let field = $state<HTMLButtonElement>();
  const id = $props.id();

  loadShortcut().then((loaded) => (current = loaded)).catch((caught) => (error = message(caught)));

  async function choose(shortcut: string) {
    saving = true;
    error = "";
    try {
      current = await setShortcut(shortcut);
    } catch (caught) {
      error = message(caught);
    } finally {
      saving = false;
      recording = false;
    }
  }

  async function start() {
    recording = true;
    await tick();
    field?.focus();
  }

  // Like the shortcut fields in the system settings: click, then press the new combination.
  function record(event: KeyboardEvent) {
    if (!recording) return;
    event.preventDefault();
    if (event.key === "Escape") {
      recording = false;
      return;
    }
    const shortcut = fromEvent(event);
    if (shortcut) void choose(shortcut);
  }
</script>

<Page title={m.desktop_nav_search()}>
  {#if error}<Alert>{error}</Alert>{/if}
  <div class="field">
    <span class="pl-field-label" id={`${id}-label`}>{m.desktop_shortcut()}</span>
    <button
      bind:this={field}
      class={["pl-field", "pl-field-trigger", "recorder", { recording }]}
      aria-labelledby={`${id}-label`} aria-describedby={`${id}-hint`}
      disabled={!current || saving}
      onclick={start} onkeydown={record} onblur={() => (recording = false)}
    >
      <span class="keys">
        {#if recording}
          <span class="prompt">{m.desktop_shortcut_press()}</span>
        {:else if current}
          {#each keys(current.shortcut) as key, index (index)}<kbd>{key}</kbd>{/each}
        {/if}
      </span>
      <Keyboard size={18} aria-hidden="true" />
    </button>
    {#if current && !current.registered}
      <Note tone="error">{m.desktop_shortcut_unregistered()}</Note>
    {/if}
    <p class="pl-field-hint" id={`${id}-hint`}>{m.desktop_shortcut_hint()}</p>
    {#if current && current.shortcut !== DEFAULT && !recording}
      <div><Button variant="link" disabled={saving} onclick={() => void choose(DEFAULT)}>{m.desktop_shortcut_reset({ shortcut: display(DEFAULT) })}</Button></div>
    {/if}
  </div>
</Page>

<style>
  .field { display: grid; gap: .5rem; max-width: 22rem; }
  .recorder { color: var(--color-muted); }
  .recording { box-shadow: var(--shadow-focus); }
  .keys { flex: 1; display: flex; align-items: center; gap: .3rem; min-width: 0; }
  .prompt { color: var(--color-placeholder); }
  kbd {
    min-width: 1.75rem;
    padding: .15rem .45rem;
    border-radius: var(--radius-xs);
    background: var(--color-surface-muted);
    box-shadow: inset 0 -1px 0 var(--color-line-strong);
    color: var(--color-ink);
    font-family: inherit;
    font-size: var(--type-small);
    font-weight: var(--weight-semibold);
    text-align: center;
  }
</style>
