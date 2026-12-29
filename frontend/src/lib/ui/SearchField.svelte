<script lang="ts">
  import { Input } from "bits-ui";
  import Search from "@lucide/svelte/icons/search";
  import X from "@lucide/svelte/icons/x";

  type Props = {
    value?: string;
    placeholder?: string;
    /** Names the field for assistive technology; the placeholder is not enough. */
    label: string;
    /** Smaller, for a toolbar rather than a page's main search. */
    compact?: boolean;
    /** Focuses the field as soon as it appears, e.g. after a search button opened it. */
    focusOnMount?: boolean;
    onSearch?: (query: string) => void;
    /** The clear button empties the field and ends the search it shows. */
    onClear?: () => void;
    onkeydown?: (event: KeyboardEvent) => void;
    onfocusout?: (event: FocusEvent) => void;
  };

  let {
    value = $bindable(""), placeholder, label, compact = false, focusOnMount = false, onSearch, onClear, onkeydown,
    onfocusout,
  }: Props = $props();
  let input = $state<HTMLInputElement | null>(null);

  $effect(() => {
    if (focusOnMount && input) input.focus();
  });

  function clear() {
    value = "";
    input?.focus();
    onClear?.();
  }

  function submit(event: SubmitEvent) {
    event.preventDefault();
    onSearch?.(value.trim());
  }
</script>

<form class={["search", { compact }]} role="search" onsubmit={submit} {onfocusout}>
  <Search class="icon" size={compact ? 18 : 22} aria-hidden="true" />
  <Input.Root type="search" bind:value bind:ref={input} {placeholder} aria-label={label} autocomplete="off" {onkeydown}>
    {#snippet child({ props })}<input {...props} class="input" />{/snippet}
  </Input.Root>
  {#if value}
    <button type="button" class="clear" aria-label="Clear search" title="Clear search" onclick={clear}>
      <X size={compact ? 16 : 18} aria-hidden="true" />
    </button>
  {/if}
</form>

<style>
  .search { position: relative; width: 100%; }
  .search :global(.icon) {
    position: absolute;
    top: 50%;
    left: 1.25rem;
    color: var(--color-muted);
    transform: translateY(-50%);
    pointer-events: none;
  }
  .compact :global(.icon) { left: .95rem; }
  .input {
    width: 100%;
    min-height: 3.75rem;
    padding: 0 1.4rem 0 3.4rem;
    border: none;
    border-radius: 999px;
    background: var(--color-surface);
    box-shadow: var(--shadow-md);
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: 1.1rem;
    transition: box-shadow .15s ease;
  }
  /* The browser's own clear button only empties the text; ours ends the search. */
  .input::-webkit-search-cancel-button { display: none; }
  .clear {
    position: absolute;
    top: 50%;
    right: .9rem;
    width: 1.75rem;
    height: 1.75rem;
    display: grid;
    place-items: center;
    padding: 0;
    border: none;
    border-radius: 999px;
    background: transparent;
    color: var(--color-muted);
    transform: translateY(-50%);
    cursor: pointer;
  }
  .compact .clear { right: .5rem; }
  .clear:hover { background: var(--color-surface-muted); color: var(--color-ink); }
  .clear:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .input { padding-right: 3rem; }
  .compact .input { min-height: 2.5rem; padding: 0 2.4rem 0 2.6rem; box-shadow: var(--shadow-sm); font-size: var(--type-small); }
  .input::placeholder { color: var(--color-placeholder); }
  .input:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  @media (forced-colors: active) { .input:focus-visible { outline: 2px solid; } }
</style>
