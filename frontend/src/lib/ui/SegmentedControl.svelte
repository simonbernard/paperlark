<script lang="ts" generics="T extends string">
  import { ToggleGroup } from "bits-ui";
  import type { IconComponent } from "./types";

  type Option = { value: T; label: string; icon?: IconComponent };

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
  const vertical = $derived(orientation === "vertical");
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
    <div {...props} class={["group", orientation]}>
      {#each options as option (option.value)}
        <ToggleGroup.Item value={option.value}>
          {#snippet child({ props })}
            <!-- Vertical, the options are navigation rows, like the rail's other entries. -->
            <button
              {...props}
              class={vertical ? ["pl-nav-row", compact && "pl-nav-row-compact"] : "item"}
              title={compact ? option.label : undefined}
            >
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
  .horizontal { padding: .25rem; border-radius: var(--radius-full); background: var(--color-line); }
  .vertical { display: flex; flex-direction: column; gap: .15rem; }
  .item {
    min-height: var(--nav-row-height);
    display: flex;
    align-items: center;
    gap: .6rem;
    padding: 0 1rem;
    border: none;
    border-radius: var(--radius-full);
    background: transparent;
    color: var(--color-muted);
    font-family: var(--font-body);
    font-size: var(--type-small);
    font-weight: var(--weight-semibold);
    white-space: nowrap;
    cursor: pointer;
    transition: background var(--duration-fast) var(--ease), box-shadow var(--duration-fast) var(--ease), color var(--duration-fast) var(--ease);
  }
  .item:hover { color: var(--color-ink); }
  .item[data-state="on"] { background: var(--color-surface); box-shadow: var(--shadow-sm); color: var(--color-ink); }
  @media (forced-colors: active) { .item[data-state="on"] { text-decoration: underline; } }
</style>
