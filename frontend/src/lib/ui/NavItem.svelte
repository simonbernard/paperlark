<script lang="ts">
  import { Collapsible } from "bits-ui";
  import ChevronRight from "@lucide/svelte/icons/chevron-right";
  import type { Component, Snippet } from "svelte";

  type Props = {
    label: string;
    icon?: Component<{ size?: number; "aria-hidden"?: "true" }>;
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
    <button class={["item", { active, compact }]} aria-current={active ? "page" : undefined} title={compact ? label : undefined} {onclick}>
      {#if Icon}<Icon size={18} aria-hidden="true" />{/if}
      <span class={compact ? "sr-only" : "label"}>{label}</span>
      {#if count && !compact}<span class="count">{count}</span>{/if}
    </button>
    {#if actions && !compact}<span class="actions">{@render actions()}</span>{/if}
    {#if children && !compact}
      <Collapsible.Trigger aria-label={`${open ? "Collapse" : "Expand"} ${label}`}>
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
  .node { list-style: none; }
  .children { margin: 0; padding: 0; }
  .children[hidden] { display: none; }
  .row { position: relative; display: flex; align-items: center; padding-left: calc(var(--depth) * 1rem); }
  .actions { position: absolute; right: .35rem; display: flex; opacity: 0; transition: opacity .15s ease; }
  .row:hover .actions, .row:focus-within .actions { opacity: 1; }
  .row:hover .count, .row:focus-within .count { visibility: hidden; }
  .toggle {
    position: absolute;
    left: calc(var(--depth) * 1rem - 1rem);
    width: .95rem;
    height: 1.6rem;
    display: grid;
    place-items: center;
    padding: 0;
    border: none;
    border-radius: 6px;
    background: transparent;
    color: var(--color-muted);
    cursor: pointer;
    transition: transform .15s ease;
  }
  .toggle[data-state="open"] { transform: rotate(90deg); }
  .item {
    min-width: 0;
    min-height: 2.35rem;
    display: flex;
    flex: 1;
    align-items: center;
    gap: .6rem;
    padding: 0 .7rem;
    border: none;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--type-small);
    text-align: left;
    cursor: pointer;
    transition: background .15s ease, box-shadow .15s ease;
  }
  .item:hover { background: var(--color-surface); box-shadow: var(--shadow-sm); }
  .item.active { background: var(--color-surface); box-shadow: var(--shadow-sm); color: var(--color-accent); font-weight: 650; }
  .item.compact { width: 2.35rem; flex: none; justify-content: center; padding: 0; }
  .label { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .count { color: var(--color-muted); font-size: var(--type-caption); font-weight: 650; }
  .item:focus-visible, .toggle:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  @media (forced-colors: active) {
    .item:focus-visible, .toggle:focus-visible { outline: 2px solid; }
    .item.active { text-decoration: underline; }
  }
</style>
