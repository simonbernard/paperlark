<script lang="ts">
  import { DropdownMenu } from "bits-ui";
  import type { Component, Snippet } from "svelte";

  type Item = { label: string; onSelect: () => void; icon?: Component<{ size?: number; "aria-hidden"?: "true" }> };

  type Props = {
    /** Names the trigger for assistive technology. */
    label: string;
    /** Shown in the trigger, usually an icon. */
    trigger: Snippet;
    /** Optional text above the items, e.g. who is signed in. */
    header?: string;
    items: Item[];
    /** "row" stretches the trigger to full width, e.g. at the bottom of a sidebar; "button"
        looks like a secondary Button, for menus among other actions. */
    variant?: "icon" | "row" | "button";
    disabled?: boolean;
    side?: "top" | "right" | "bottom" | "left";
    align?: "start" | "center" | "end";
    open?: boolean;
  };

  let {
    label, trigger, header, items, variant = "icon", side = "bottom", align = "end", open = $bindable(false), disabled = false,
  }: Props = $props();
</script>

<DropdownMenu.Root bind:open>
  <DropdownMenu.Trigger aria-label={variant === "button" ? undefined : label} title={variant === "button" ? undefined : label} {disabled}>
    {#snippet child({ props })}<button {...props} class={variant === "button" ? "pl-button pl-button-secondary" : ["trigger", variant]}>{@render trigger()}</button>{/snippet}
  </DropdownMenu.Trigger>
  <DropdownMenu.Portal>
    <DropdownMenu.Content {side} {align} sideOffset={8}>
      {#snippet child({ wrapperProps, props })}
        <div {...wrapperProps}>
          <div {...props} class="content">
            {#if header}<p class="header">{header}</p>{/if}
            {#each items as item (item.label)}
              <DropdownMenu.Item onSelect={item.onSelect}>
                {#snippet child({ props })}
                  <div {...props} class="item">
                    {#if item.icon}<item.icon size={16} aria-hidden="true" />{/if}
                    {item.label}
                  </div>
                {/snippet}
              </DropdownMenu.Item>
            {/each}
          </div>
        </div>
      {/snippet}
    </DropdownMenu.Content>
  </DropdownMenu.Portal>
</DropdownMenu.Root>

<style>
  .trigger {
    padding: 0;
    border: none;
    color: var(--color-ink);
    font-family: var(--font-body);
    cursor: pointer;
  }
  .icon {
    width: 2.5rem;
    height: 2.5rem;
    display: grid;
    place-items: center;
    border-radius: 999px;
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
  }
  .row {
    width: 100%;
    display: flex;
    align-items: center;
    gap: .6rem;
    padding: .175rem;
    border-radius: var(--radius-sm);
    background: transparent;
    text-align: left;
    transition: background .15s ease, box-shadow .15s ease;
  }
  .row:hover, .row[data-state="open"] { background: var(--color-surface); box-shadow: var(--shadow-sm); }
  .trigger:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .content {
    max-height: min(22rem, var(--bits-floating-available-height, 22rem));
    overflow-y: auto;
    min-width: 14rem;
    padding: .4rem;
    border-radius: var(--radius-md);
    background: var(--color-surface);
    box-shadow: var(--shadow-lg);
    font-family: var(--font-body);
  }
  .header {
    margin: 0;
    padding: .55rem .75rem .65rem;
    color: var(--color-muted);
    font-size: var(--type-small);
    overflow-wrap: anywhere;
  }
  .item {
    display: flex;
    align-items: center;
    gap: .6rem;
    padding: .6rem .75rem;
    border-radius: var(--radius-sm);
    color: var(--color-ink);
    font-size: var(--type-small);
    cursor: pointer;
    outline: none;
  }
  .item[data-highlighted] { background: var(--color-accent-soft); color: var(--color-accent-hover); }
  @media (forced-colors: active) {
    .trigger:focus-visible { outline: 2px solid; }
    .item[data-highlighted] { outline: 2px solid; }
  }
</style>
