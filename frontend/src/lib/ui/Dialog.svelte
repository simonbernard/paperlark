<script lang="ts">
  import { Dialog } from "bits-ui";
  import X from "@lucide/svelte/icons/x";
  import type { Snippet } from "svelte";

  type Props = {
    open?: boolean;
    title: string;
    /** Read with the title by assistive technology. */
    description?: string;
    children: Snippet;
  };

  let { open = $bindable(false), title, description, children }: Props = $props();
</script>

<Dialog.Root bind:open>
  <Dialog.Portal>
    <Dialog.Overlay>
      {#snippet child({ props })}<div {...props} class="overlay"></div>{/snippet}
    </Dialog.Overlay>
    <Dialog.Content>
      {#snippet child({ props })}
        <div {...props} class="dialog">
          <header class="header">
            <Dialog.Title>
              {#snippet child({ props })}<h2 {...props} class="title">{title}</h2>{/snippet}
            </Dialog.Title>
            <Dialog.Close aria-label="Close" title="Close">
              {#snippet child({ props })}<button {...props} class="close"><X size={18} aria-hidden="true" /></button>{/snippet}
            </Dialog.Close>
          </header>
          {#if description}
            <Dialog.Description>
              {#snippet child({ props })}<p {...props} class="description">{description}</p>{/snippet}
            </Dialog.Description>
          {/if}
          {@render children()}
        </div>
      {/snippet}
    </Dialog.Content>
  </Dialog.Portal>
</Dialog.Root>

<style>
  .overlay { position: fixed; inset: 0; z-index: 60; background: #1c191740; }
  .dialog {
    position: fixed;
    top: 50%;
    left: 50%;
    z-index: 61;
    width: min(32rem, calc(100vw - 2rem));
    max-height: calc(100vh - 2rem);
    overflow-y: auto;
    padding: 1.75rem;
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-lg);
    font-family: var(--font-body);
    transform: translate(-50%, -50%);
  }
  .header { display: flex; align-items: flex-start; gap: 1rem; }
  .title {
    flex: 1;
    margin: 0;
    font-family: var(--font-heading);
    font-size: var(--type-heading);
    font-weight: 400;
    line-height: 1.2;
    letter-spacing: -.035em;
  }
  .close {
    width: 2rem;
    height: 2rem;
    display: grid;
    place-items: center;
    flex: none;
    padding: 0;
    border: none;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-muted);
    cursor: pointer;
  }
  .close:hover { background: var(--color-background); color: var(--color-ink); }
  .close:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .description { margin: .6rem 0 0; color: var(--color-muted); font-size: var(--type-small); line-height: 1.6; }
  @media (forced-colors: active) {
    .dialog { outline: 1px solid; }
    .close:focus-visible { outline: 2px solid; }
  }
</style>
