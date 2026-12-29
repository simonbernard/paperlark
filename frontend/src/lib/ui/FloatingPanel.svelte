<script lang="ts">
  import { Collapsible } from "bits-ui";
  import ChevronDown from "@lucide/svelte/icons/chevron-down";
  import X from "@lucide/svelte/icons/x";
  import type { Snippet } from "svelte";

  type Props = {
    title: string;
    /** Minimized panels show only their title bar. */
    open?: boolean;
    /** Shows a close button when given. */
    onClose?: () => void;
    children: Snippet;
  };

  let { title, open = $bindable(true), onClose, children }: Props = $props();
</script>

<Collapsible.Root bind:open>
  {#snippet child({ props })}
    <section {...props} class="panel" aria-label={title}>
      <header class="header">
        <!-- Announces changes such as "2 uploads complete" without moving focus. -->
        <h2 class="title" aria-live="polite">{title}</h2>
        <Collapsible.Trigger aria-label={open ? "Minimize" : "Expand"} title={open ? "Minimize" : "Expand"}>
          {#snippet child({ props })}
            <button {...props} class="action toggle"><ChevronDown size={18} aria-hidden="true" /></button>
          {/snippet}
        </Collapsible.Trigger>
        {#if onClose}
          <button class="action" aria-label="Close" title="Close" onclick={onClose}><X size={18} aria-hidden="true" /></button>
        {/if}
      </header>
      <Collapsible.Content>
        {#snippet child({ props })}<div {...props} class="body">{@render children()}</div>{/snippet}
      </Collapsible.Content>
    </section>
  {/snippet}
</Collapsible.Root>

<style>
  .panel {
    width: min(24rem, calc(100vw - 2rem));
    overflow: hidden;
    border-radius: var(--radius-md);
    background: var(--color-surface);
    box-shadow: var(--shadow-lg);
  }
  .header { display: flex; align-items: center; gap: .25rem; padding: .65rem .6rem .65rem 1.1rem; }
  .title { min-width: 0; flex: 1; margin: 0; font-size: var(--type-small); font-weight: 650; }
  .action {
    width: 2rem;
    height: 2rem;
    display: grid;
    place-items: center;
    padding: 0;
    border: none;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-muted);
    cursor: pointer;
    transition: background .15s ease, transform .15s ease;
  }
  .action:hover { background: var(--color-background); color: var(--color-ink); }
  .action:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .toggle[data-state="closed"] { transform: rotate(180deg); }
  .body { max-height: 18rem; overflow-y: auto; padding: 0 .6rem .6rem; }
  .body[hidden] { display: none; }
  @media (forced-colors: active) {
    .panel { outline: 1px solid; }
    .action:focus-visible { outline: 2px solid; }
  }
</style>
