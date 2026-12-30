<script lang="ts">
  import { Input } from "bits-ui";
  import Search from "@lucide/svelte/icons/search";
  import X from "@lucide/svelte/icons/x";
  import { m } from "../../paraglide/messages";
  import IconButton from "./IconButton.svelte";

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
  <span class="icon"><Search size={compact ? 18 : 22} aria-hidden="true" /></span>
  <Input.Root type="search" bind:value bind:ref={input} {placeholder} aria-label={label} autocomplete="off" {onkeydown}>
    {#snippet child({ props })}<input {...props} class="input" />{/snippet}
  </Input.Root>
  {#if value}
    <span class="clear">
      <IconButton label={m.ui_search_field_clear()} size={compact ? "sm" : "md"} variant="ghost" onclick={clear}>
        <X size={compact ? 16 : 18} aria-hidden="true" />
      </IconButton>
    </span>
  {/if}
</form>

<style>
  .search { --inset: 1.25rem; position: relative; width: 100%; }
  .compact { --inset: .95rem; }
  .icon, .clear { position: absolute; top: 50%; display: grid; transform: translateY(-50%); }
  .icon { left: var(--inset); color: var(--color-muted); pointer-events: none; }
  .clear { right: .9rem; }
  .compact .clear { right: .4rem; }
  .input {
    width: 100%;
    min-height: 3.75rem;
    padding: 0 3rem 0 3.4rem;
    border: none;
    border-radius: var(--radius-full);
    background: var(--color-surface);
    box-shadow: var(--shadow-md);
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--type-lead);
    transition: box-shadow var(--duration-fast) var(--ease);
  }
  .compact .input { min-height: var(--control-lg); padding: 0 2.4rem 0 2.6rem; box-shadow: var(--shadow-sm); font-size: var(--type-small); }
  .input:focus-visible { box-shadow: var(--shadow-focus); }
  .input::placeholder { color: var(--color-placeholder); }
  /* The browser's own clear button only empties the text; ours ends the search. */
  .input::-webkit-search-cancel-button { display: none; }
</style>
