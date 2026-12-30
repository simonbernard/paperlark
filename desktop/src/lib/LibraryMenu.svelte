<script lang="ts">
  import Check from "@lucide/svelte/icons/check";
  import ChevronDown from "@lucide/svelte/icons/chevron-down";
  import FileText from "@lucide/svelte/icons/file-text";
  import Images from "@lucide/svelte/icons/images";
  import { Select } from "bits-ui";
  import type { Library } from "$frontend/lib/api";
  import { m } from "$frontend/paraglide/messages";

  type Props = {
    value: Library;
    /** The palette makes room for the open list. */
    open: boolean;
    /** After a choice, e.g. to put the focus back into the query. */
    onPicked?: () => void;
  };

  let { value = $bindable(), open = $bindable(false), onPicked }: Props = $props();

  const options = $derived([
    { value: "documents" as const, label: m.desktop_search_documents(), icon: FileText },
    { value: "photos" as const, label: m.desktop_search_photos(), icon: Images },
  ]);
  const current = $derived(options.find((option) => option.value === value) ?? options[0]);
</script>

<!-- Like a chat's model selector: the library to search, inside the search field. -->
<Select.Root
  type="single" items={options} bind:open
  bind:value={() => value, (next) => { if (next) { value = next as Library; onPicked?.(); } }}
>
  <Select.Trigger aria-label={m.desktop_search_library()}>
    {#snippet child({ props })}
      <button {...props} class="trigger">
        <current.icon size={15} aria-hidden="true" />
        <span>{current.label}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </button>
    {/snippet}
  </Select.Trigger>
  <Select.Portal>
    <Select.Content sideOffset={6} align="end">
      {#snippet child({ wrapperProps, props })}
        <div {...wrapperProps} class="pl-popover-layer">
          <div {...props} class="pl-popover list">
            {#each options as option (option.value)}
              <Select.Item value={option.value} label={option.label}>
                {#snippet child({ props, selected })}
                  <div {...props} class="pl-option">
                    <option.icon size={16} aria-hidden="true" />
                    <span class="label">{option.label}</span>
                    {#if selected}<Check size={16} aria-hidden="true" />{/if}
                  </div>
                {/snippet}
              </Select.Item>
            {/each}
          </div>
        </div>
      {/snippet}
    </Select.Content>
  </Select.Portal>
</Select.Root>

<style>
  .trigger {
    display: inline-flex;
    align-items: center;
    gap: .35rem;
    flex: none;
    padding: .35rem .6rem;
    border: none;
    border-radius: var(--radius-full);
    background: transparent;
    color: var(--color-ink);
    font: inherit;
    font-size: var(--type-small);
    font-weight: var(--weight-semibold);
    cursor: pointer;
    transition: background var(--duration-fast) var(--ease);
  }
  .trigger:hover, .trigger[data-state="open"] { background: var(--color-accent-soft); }
  .trigger:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .list { min-width: 11rem; }
  .label { flex: 1; }
</style>
