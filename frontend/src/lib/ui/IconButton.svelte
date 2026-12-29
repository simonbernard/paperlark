<script lang="ts">
  import { Button } from "bits-ui";
  import type { Snippet } from "svelte";

  type Props = Button.RootProps & {
    /** Read by assistive technology, since the button shows only an icon. */
    label: string;
    children: Snippet;
    /** For buttons that open something, e.g. a pane: whether it is open. */
    pressed?: boolean;
  };

  let { label, children, pressed, ...rest }: Props = $props();
  const rootProps = $derived({ type: "button", ...rest } as Button.RootProps);
</script>

<Button.Root {...rootProps} class={["pl-icon-button", pressed && "pl-icon-button-pressed"].filter(Boolean).join(" ")} aria-label={label} title={label} aria-pressed={pressed}>
  {@render children()}
</Button.Root>

<style>
  /* Bits UI renders the element, so styles are global under the pl-icon-button prefix. */
  :global(.pl-icon-button) {
    width: 2.5rem;
    height: 2.5rem;
    display: inline-grid;
    place-items: center;
    flex: none;
    padding: 0;
    border: none;
    border-radius: 999px;
    background: transparent;
    color: var(--color-muted);
    cursor: pointer;
    transition: background .15s ease, box-shadow .15s ease;
  }
  :global(.pl-icon-button:hover), :global(.pl-icon-button-pressed) {
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
    color: var(--color-ink);
  }
  :global(.pl-icon-button-pressed) { color: var(--color-accent); }
  :global(.pl-icon-button:focus-visible) { outline: none; box-shadow: var(--shadow-focus); }
  @media (forced-colors: active) { :global(.pl-icon-button:focus-visible) { outline: 2px solid; } }
</style>
