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
          <button {...props} class="trigger">
            <ChevronRight class="chevron" size={14} aria-hidden="true" />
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
    border-radius: 6px;
    background: none;
    color: var(--color-muted);
    font-family: var(--font-body);
    font-size: var(--type-caption);
    font-weight: 700;
    letter-spacing: .14em;
    text-transform: uppercase;
    cursor: pointer;
  }
  .trigger:hover { color: var(--color-ink); }
  .trigger :global(.chevron) { transition: transform .15s ease; }
  .trigger[data-state="open"] :global(.chevron) { transform: rotate(90deg); }
  .trigger:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .content[hidden] { display: none; }
  @media (forced-colors: active) { .trigger:focus-visible { outline: 2px solid; } }
</style>
