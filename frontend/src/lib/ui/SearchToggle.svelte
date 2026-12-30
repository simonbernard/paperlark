<script lang="ts">
  import Search from "@lucide/svelte/icons/search";
  import { tick } from "svelte";
  import IconButton from "./IconButton.svelte";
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
  let button = $state<HTMLButtonElement | null>(null);

  // A search in progress, e.g. from the URL, keeps the field open.
  $effect(() => {
    if (value.trim()) open = true;
  });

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
  <IconButton bind:ref={button} {label} onclick={() => (open = true)}><Search size={18} aria-hidden="true" /></IconButton>
{/if}

<style>
  .field { width: min(22rem, 100%); }
</style>
