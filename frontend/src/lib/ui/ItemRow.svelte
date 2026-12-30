<script lang="ts">
  import type { Snippet } from "svelte";
  import Chip from "./Chip.svelte";
  import type { IconComponent } from "./types";

  type Props = {
    label: string;
    /** A line of detail below the label. */
    meta?: string;
    /** A short tag after the label, e.g. "This browser". */
    badge?: string;
    icon?: IconComponent;
    /** Buttons at the end of the row. */
    actions?: Snippet;
    /** Shown below, across the whole row, e.g. a field. */
    children?: Snippet;
  };

  let { label, meta, badge, icon: Icon, actions, children }: Props = $props();
</script>

<!-- A row of a settings list: a user, an invitation, a signed-in device. Put it in a <List gap="md">. -->
<li class="row">
  {#if Icon}<span class="icon"><Icon size={18} aria-hidden="true" /></span>{/if}
  <span class="text">
    <span class="label">{label}{#if badge}<Chip>{badge}</Chip>{/if}</span>
    {#if meta}<span class="meta">{meta}</span>{/if}
  </span>
  {#if actions}<span class="actions">{@render actions()}</span>{/if}
  {#if children}<div class="extra">{@render children()}</div>{/if}
</li>

<style>
  .row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: .75rem 1rem;
    padding: .75rem 1rem;
    border-radius: var(--radius-sm);
    background: var(--color-background);
  }
  .icon { display: grid; flex: none; place-items: center; color: var(--color-muted); }
  .text { min-width: 0; display: grid; flex: 1; gap: .15rem; }
  .label { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; font-weight: var(--weight-semibold); overflow-wrap: anywhere; }
  .meta { color: var(--color-muted); font-size: var(--type-small); }
  .actions { display: flex; flex-wrap: wrap; gap: .5rem; }
  .extra { flex-basis: 100%; }
  .extra:empty { display: none; }
</style>
