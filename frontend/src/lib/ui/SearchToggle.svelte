<script lang="ts">
  import Search from "@lucide/svelte/icons/search";
  import { tick } from "svelte";
  import SearchField from "./SearchField.svelte";

  type Props = {
    value?: string;
    /** Names the field and its button for assistive technology. */
    label: string;
    placeholder?: string;
    onSearch?: (query: string) => void;
    /** Esc empties the field; the search it showed ends. */
    onClear?: () => void;
  };

  let { value = $bindable(""), label, placeholder, onSearch, onClear }: Props = $props();
  let open = $state(false);

  // A search in progress, e.g. from the URL, keeps the field open.
  $effect(() => {
    if (value.trim()) open = true;
  });
  let button = $state<HTMLButtonElement>();

  async function close() {
    open = false;
    await tick();
    button?.focus();
  }

  function keydown(event: KeyboardEvent) {
    if (event.key !== "Escape") return;
    event.preventDefault();
    const had = value.trim() !== "";
    value = "";
    void close();
    if (had) onClear?.();
  }

  // Leaving an empty field closes it again; a query keeps it open.
  function focusout(event: FocusEvent) {
    const leaving = !(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node | null);
    if (leaving && !value.trim()) open = false;
  }
</script>

{#if open}
  <div class="field">
    <SearchField bind:value {label} {placeholder} {onSearch} compact focusOnMount onkeydown={keydown} onfocusout={focusout} onClear={() => { void close(); onClear?.(); }} />
  </div>
{:else}
  <button bind:this={button} class="toggle" aria-label={label} title={label} onclick={() => (open = true)}>
    <Search size={18} aria-hidden="true" />
  </button>
{/if}

<style>
  .field { width: min(22rem, 100%); }
  .toggle {
    width: 2.5rem;
    height: 2.5rem;
    display: grid;
    place-items: center;
    padding: 0;
    border: none;
    border-radius: 999px;
    background: transparent;
    color: var(--color-muted);
    cursor: pointer;
    transition: background .15s ease, box-shadow .15s ease;
  }
  .toggle:hover { background: var(--color-surface); box-shadow: var(--shadow-sm); color: var(--color-ink); }
  .toggle:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  @media (forced-colors: active) { .toggle:focus-visible { outline: 2px solid; } }
</style>
