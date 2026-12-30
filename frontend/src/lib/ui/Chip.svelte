<script lang="ts">
  import X from "@lucide/svelte/icons/x";
  import type { Snippet } from "svelte";
  import { m } from "../../paraglide/messages";
  import IconButton from "./IconButton.svelte";
  import type { IconComponent } from "./types";

  type Props = {
    children: Snippet;
    /** sm for tags and badges; md for chips that do something. */
    size?: "sm" | "md";
    /** soft: accent tint; raised: white and lifted, offered rather than applied; muted: grey. */
    tone?: "soft" | "raised" | "muted";
    icon?: IconComponent;
    /** A number after the label, e.g. how many documents. */
    count?: number;
    /** Makes the chip a button. */
    onclick?: () => void;
    /** Adds a remove button at the end. */
    onRemove?: () => void;
    removeLabel?: string;
    /** For a chip button that opens something: whether it is open. */
    selected?: boolean;
    disabled?: boolean;
    title?: string;
  };

  let {
    children, size = "sm", tone = "soft", icon: Icon, count, onclick, onRemove, removeLabel, selected,
    disabled = false, title,
  }: Props = $props();
  const classes = $derived(["chip", size, tone, { selected, removable: !!onRemove }]);
</script>

{#snippet content()}
  {#if Icon}<Icon size={14} aria-hidden="true" />{/if}
  <span class="label">{@render children()}</span>
  {#if count !== undefined}<span class="count">{count}</span>{/if}
{/snippet}

{#if onclick}
  <button class={classes} {title} {disabled} aria-pressed={selected} {onclick}>{@render content()}</button>
{:else}
  <span class={classes} {title}>
    {@render content()}
    {#if onRemove}
      <IconButton label={removeLabel ?? m.common_remove()} tooltip={m.common_remove()} size="xs" variant="inherit" {disabled} onclick={onRemove}>
        <X size={14} aria-hidden="true" />
      </IconButton>
    {/if}
  </span>
{/if}

<style>
  .chip {
    min-width: 0;
    display: inline-flex;
    flex: none;
    align-items: center;
    gap: .35rem;
    border: none;
    border-radius: var(--radius-full);
    font-family: var(--font-body);
    font-weight: var(--weight-semibold);
    white-space: nowrap;
  }
  .label { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
  .sm { padding: .15rem .6rem; font-size: var(--type-caption); }
  .md { min-height: var(--control-md); padding: 0 .8rem; font-size: var(--type-small); }
  .md.removable { padding-right: .25rem; }
  .soft { background: var(--color-accent-soft); color: var(--color-on-accent-soft); }
  .muted { background: var(--color-surface-muted); color: var(--color-muted); }
  .raised { background: var(--color-surface); box-shadow: var(--shadow-sm); color: var(--color-ink); font-weight: var(--weight-regular); }
  .count { color: var(--color-muted); font-size: var(--type-caption); font-weight: var(--weight-semibold); }
  .sm .count { font-weight: var(--weight-regular); }
  button.chip { cursor: pointer; transition: box-shadow var(--duration-fast) var(--ease), color var(--duration-fast) var(--ease); }
  button.chip:not(:disabled):hover { box-shadow: var(--shadow-md); color: var(--color-accent); }
  button.chip:disabled { opacity: .6; cursor: default; }
  .selected { color: var(--color-accent); font-weight: var(--weight-semibold); }
</style>
