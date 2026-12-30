<script lang="ts">
  import { Collapsible } from "bits-ui";
  import ChevronRight from "@lucide/svelte/icons/chevron-right";
  import type { Snippet } from "svelte";

  type Props = {
    title: string;
    open?: boolean;
    children: Snippet;
  };

  let { title, open = $bindable(false), children }: Props = $props();
</script>

<Collapsible.Root bind:open>
  {#snippet child({ props })}
    <div {...props} class="disclosure">
      <Collapsible.Trigger>
        {#snippet child({ props })}
          <!-- Reads like a section heading (see SectionHeading), with an arrow that turns when open. -->
          <button {...props} class="trigger">
            <span class="chevron"><ChevronRight size={14} aria-hidden="true" /></span>
            <span>{title}</span>
          </button>
        {/snippet}
      </Collapsible.Trigger>
      <Collapsible.Content>
        {#snippet child({ props })}<div {...props} class="content">{@render children()}</div>{/snippet}
      </Collapsible.Content>
    </div>
  {/snippet}
</Collapsible.Root>

<style>
  .disclosure { display: grid; gap: .6rem; }
  .trigger {
    display: inline-flex;
    align-items: center;
    gap: .4rem;
    justify-self: start;
    padding: .15rem .25rem .15rem 0;
    border: none;
    border-radius: var(--radius-xs);
    background: none;
    color: var(--color-muted);
    font-family: var(--font-body);
    font-size: var(--type-caption);
    font-weight: var(--weight-bold);
    letter-spacing: var(--tracking-caps);
    text-transform: uppercase;
    cursor: pointer;
  }
  .trigger:hover { color: var(--color-ink); }
  .chevron { display: grid; transition: transform var(--duration-fast) var(--ease); }
  .trigger[data-state="open"] .chevron { transform: rotate(90deg); }
  .content[hidden] { display: none; }
</style>
