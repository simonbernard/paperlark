<script lang="ts">
  import { Collapsible } from "bits-ui";
  import ChevronRight from "@lucide/svelte/icons/chevron-right";
  import type { Snippet } from "svelte";
  import { m } from "../../paraglide/messages";
  import type { IconComponent } from "./types";

  type Props = {
    label: string;
    icon?: IconComponent;
    count?: number;
    active?: boolean;
    depth?: number;
    /** Icon only, e.g. in a collapsed sidebar; the label stays available to assistive technology. */
    compact?: boolean;
    onclick: () => void;
    /** Nested items; makes the item expandable. */
    children?: Snippet;
    /** Small buttons at the end of the row, shown on hover or keyboard focus. */
    actions?: Snippet;
    open?: boolean;
  };

  let { label, icon: Icon, count, active = false, depth = 0, compact = false, onclick, children, actions, open = $bindable(false) }: Props = $props();
</script>

{#snippet row()}
  <!-- The expand arrow hangs into the space left of the row (the sidebar's padding, or the
       parent's indent), so items line up whether or not they can expand. -->
  <div class="row" style:--depth={depth}>
    <button
      class={["pl-nav-row", "item", compact && "pl-nav-row-compact"]}
      aria-current={active ? "page" : undefined}
      title={compact ? label : undefined}
      {onclick}
    >
      {#if Icon}<Icon size={18} aria-hidden="true" />{/if}
      <span class={compact ? "sr-only" : "label"}>{label}</span>
      {#if count && !compact}<span class="count">{count}</span>{/if}
    </button>
    {#if actions && !compact}<span class="actions">{@render actions()}</span>{/if}
    {#if children && !compact}
      <Collapsible.Trigger aria-label={open ? m.ui_nav_item_collapse({ label }) : m.ui_nav_item_expand({ label })}>
        {#snippet child({ props })}
          <button {...props} class="toggle"><ChevronRight size={14} aria-hidden="true" /></button>
        {/snippet}
      </Collapsible.Trigger>
    {/if}
  </div>
{/snippet}

{#if children}
  <Collapsible.Root bind:open>
    {#snippet child({ props })}
      <li {...props} class="node">
        {@render row()}
        <Collapsible.Content>
          {#snippet child({ props })}<ul {...props} class="children">{@render children()}</ul>{/snippet}
        </Collapsible.Content>
      </li>
    {/snippet}
  </Collapsible.Root>
{:else}
  <li class="node">{@render row()}</li>
{/if}

<style>
  .children[hidden] { display: none; }
  .row { position: relative; display: flex; align-items: center; padding-left: calc(var(--depth) * 1rem); }
  .item:not(.pl-nav-row-compact) { flex: 1; }
  .actions { position: absolute; right: .35rem; display: flex; opacity: 0; transition: opacity var(--duration-fast) var(--ease); }
  .row:hover .actions, .row:focus-within .actions { opacity: 1; }
  .row:hover .count, .row:focus-within .count { visibility: hidden; }
  @media (hover: none) { .actions { opacity: 1; } }
  .toggle {
    position: absolute;
    left: calc(var(--depth) * 1rem - 1rem);
    width: .95rem;
    height: 1.6rem;
    display: grid;
    place-items: center;
    padding: 0;
    border: none;
    border-radius: var(--radius-xs);
    background: transparent;
    color: var(--color-muted);
    cursor: pointer;
    transition: transform var(--duration-fast) var(--ease);
  }
  .toggle[data-state="open"] { transform: rotate(90deg); }
  .label { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; }
  .count { color: var(--color-muted); font-size: var(--type-caption); font-weight: var(--weight-semibold); }
</style>
