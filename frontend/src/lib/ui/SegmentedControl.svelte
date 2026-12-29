<script lang="ts" generics="T extends string">
  import { ToggleGroup } from "bits-ui";
  import type { Component } from "svelte";

  type Option = { value: T; label: string; icon?: Component<{ size?: number; "aria-hidden"?: "true" }> };

  type Props = {
    value: T;
    options: Option[];
    /** Names the group for assistive technology. */
    label: string;
    /** Vertical stacks the options like navigation items, e.g. in a sidebar. */
    orientation?: "horizontal" | "vertical";
    /** Icons only (vertical with icons), e.g. in a collapsed sidebar. */
    compact?: boolean;
    /** Called on every click on an option, also on the one already selected. */
    onPick?: (value: T) => void;
  };

  let { value = $bindable(), options, label, orientation = "horizontal", compact = false, onPick }: Props = $props();
</script>

<!-- Clicking the active item would empty a single-choice group. The function binding makes
     Bits UI read the value from here, so an empty value is not taken over; it still counts
     as a pick of the current option. -->
<ToggleGroup.Root
  type="single"
  {orientation}
  bind:value={() => value, (next) => {
    if (next) value = next as T;
    onPick?.(value);
  }}
  aria-label={label}
>
  {#snippet child({ props })}
    <div {...props} class={["group", orientation, { compact }]}>
      {#each options as option (option.value)}
        <ToggleGroup.Item value={option.value}>
          {#snippet child({ props })}
            <button {...props} class={["item", { compact }]} title={compact ? option.label : undefined}>
              {#if option.icon}<option.icon size={18} aria-hidden="true" />{/if}
              <span class={{ "sr-only": compact }}>{option.label}</span>
            </button>
          {/snippet}
        </ToggleGroup.Item>
      {/each}
    </div>
  {/snippet}
</ToggleGroup.Root>

<style>
  .group { display: inline-flex; gap: .25rem; }
  .horizontal { padding: .25rem; border-radius: 999px; background: var(--color-line); }
  .vertical { display: flex; flex-direction: column; gap: .15rem; }
  .item {
    min-height: 2.25rem;
    display: flex;
    align-items: center;
    gap: .6rem;
    padding: 0 1rem;
    border: none;
    border-radius: 999px;
    background: transparent;
    color: var(--color-muted);
    font-family: var(--font-body);
    font-size: var(--type-small);
    font-weight: 650;
    white-space: nowrap;
    cursor: pointer;
    transition: background .15s ease, box-shadow .15s ease, color .15s ease;
  }
  .vertical .item { min-height: 2.35rem; padding: 0 .7rem; border-radius: var(--radius-sm); color: var(--color-ink); font-weight: 400; }
  .vertical .item.compact { width: 2.35rem; justify-content: center; padding: 0; }
  .item:hover { color: var(--color-ink); }
  .vertical .item:hover { background: var(--color-surface); box-shadow: var(--shadow-sm); }
  .item[data-state="on"] { background: var(--color-surface); box-shadow: var(--shadow-sm); color: var(--color-ink); }
  .vertical .item[data-state="on"] { color: var(--color-accent); font-weight: 650; }
  .item:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  @media (forced-colors: active) {
    .item:focus-visible { outline: 2px solid; }
    .item[data-state="on"] { text-decoration: underline; }
  }
</style>
