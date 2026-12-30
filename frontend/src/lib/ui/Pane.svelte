<script lang="ts">
  import ArrowLeft from "@lucide/svelte/icons/arrow-left";
  import Pencil from "@lucide/svelte/icons/pencil";
  import X from "@lucide/svelte/icons/x";
  import { tick, type Snippet } from "svelte";
  import { m } from "../../paraglide/messages";
  import { locale } from "../i18n.svelte";
  import IconButton from "./IconButton.svelte";

  type Props = {
    title: string;
    /** Names the pane for assistive technology, e.g. "Document details". */
    label: string;
    onClose: () => void;
    /** Makes the title renamable in place: a button next to it opens a field; Enter or leaving saves. */
    onRename?: (name: string) => void | Promise<void>;
    /** Names the field for assistive technology, e.g. "Document name". */
    renameLabel?: string;
    renameDisabled?: boolean;
    children: Snippet;
  };

  let { title, label, onClose, onRename, renameLabel, renameDisabled = false, children }: Props = $props();

  // German capitalizes nouns, so only English lowercases the label within a sentence.
  const inSentence = $derived(locale() === "de" ? label : label.toLowerCase());

  let renaming = $state(false);
  let name = $state("");
  let input = $state<HTMLInputElement>();
  let renameButton = $state<HTMLButtonElement | null>(null);

  // Another item in the pane ends a rename in progress, without saving it.
  $effect(() => {
    void title;
    renaming = false;
  });

  async function startRename() {
    name = title;
    renaming = true;
    await tick();
    input?.focus();
    // Select the name without its extension, as file managers do.
    const dot = name.lastIndexOf(".");
    input?.setSelectionRange(0, dot > 0 ? dot : name.length);
  }

  async function stopRename(save: boolean) {
    // Enter and Esc close the field, which fires blur as well; only the first call counts.
    if (!renaming) return;
    const trimmed = name.trim();
    renaming = false;
    if (save && trimmed && trimmed !== title) await onRename?.(trimmed);
    await tick();
    renameButton?.focus();
  }

  function keydown(event: KeyboardEvent) {
    if (event.key === "Enter") { event.preventDefault(); void stopRename(true); }
    if (event.key === "Escape") { event.preventDefault(); void stopRename(false); }
  }
</script>

<aside class="pane" aria-label={label}>
  <header class="header">
    <!-- On narrow screens the pane covers the list, so it gets a way back instead of a close button. -->
    <span class="back">
      <IconButton label={m.ui_pane_back()} size="md" variant="ghost" onclick={onClose}><ArrowLeft size={18} aria-hidden="true" /></IconButton>
    </span>
    {#if renaming}
      <input bind:this={input} bind:value={name} class="rename" aria-label={renameLabel ?? m.common_name()} maxlength={255} onkeydown={keydown} onblur={() => stopRename(true)} />
    {:else}
      <h2 class="title">{title}</h2>
      {#if onRename}
        <span class="actions">
          <IconButton bind:ref={renameButton} label={m.common_rename()} size="md" variant="ghost" disabled={renameDisabled} onclick={startRename}>
            <Pencil size={16} aria-hidden="true" />
          </IconButton>
        </span>
      {/if}
    {/if}
    <span class="close">
      <IconButton label={m.ui_pane_close({ label: inSentence })} tooltip={m.common_close()} size="md" variant="ghost" onclick={onClose}><X size={18} aria-hidden="true" /></IconButton>
    </span>
  </header>
  {@render children()}
</aside>

<style>
  .pane { display: grid; align-content: start; gap: 1.4rem; padding: 1.5rem 1.75rem 2rem; }
  .header { display: flex; align-items: flex-start; gap: .5rem; }
  /* Only as wide as its text, so the rename button sits right after it; close keeps to the edge. */
  .title, .rename {
    font-family: var(--font-heading);
    font-size: var(--type-title);
    font-weight: var(--weight-regular);
    letter-spacing: var(--tracking-title);
  }
  .title { min-width: 0; flex: 0 1 auto; margin: .2rem 0 0; line-height: 1.3; overflow-wrap: anywhere; }
  .rename {
    min-width: 0;
    flex: 1;
    padding: .35rem .6rem;
    border: none;
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    box-shadow: var(--shadow-focus);
    color: var(--color-ink);
  }
  .rename:focus-visible { outline: none; }
  .actions { display: flex; opacity: 0; transition: opacity var(--duration-fast) var(--ease); }
  .header:hover .actions, .header:focus-within .actions { opacity: 1; }
  /* Touch screens have no hover, so the actions stay visible there. */
  @media (hover: none) { .actions { opacity: 1; } }
  .close { margin-left: auto; }
  .back { display: none; }
  @media (max-width: 900px) {
    .back { display: contents; }
    .close { display: none; }
  }
  @media (forced-colors: active) { .rename { outline: 2px solid; } }
</style>
