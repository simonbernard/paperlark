<script lang="ts">
  import { Button } from "bits-ui";
  import type { Snippet } from "svelte";

  type Props = Button.RootProps & {
    children: Snippet;
    /** Shown at the far end, e.g. an arrow; hidden from assistive technology. */
    trailing?: Snippet;
    fullWidth?: boolean;
    /** Secondary actions, e.g. Cancel next to a primary button; danger for deleting. */
    variant?: "primary" | "secondary" | "danger";
  };

  let { children, trailing, fullWidth = false, variant = "primary", ...rest }: Props = $props();
  // A native button defaults to "submit"; a caller's type wins, and Bits UI drops it for links.
  const rootProps = $derived({ type: "button", ...rest } as Button.RootProps);
  const classes = $derived(
    ["pl-button", variant !== "primary" && `pl-button-${variant}`, fullWidth && "pl-button-full", trailing && "pl-button-trailing"]
      .filter(Boolean).join(" "),
  );
</script>

<Button.Root {...rootProps} class={classes}>
  <span>{@render children()}</span>
  {#if trailing}<span class="pl-button-icon" aria-hidden="true">{@render trailing()}</span>{/if}
</Button.Root>

<style>
  /* Bits UI renders the element (a button, or a link with href), so scoped styles cannot reach it;
     the pl-button prefix keeps these global rules to this component. */
  :global(.pl-button) {
    min-height: var(--control-height);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: .5rem;
    padding: 0 .9rem;
    border: none;
    border-radius: var(--radius-sm);
    background: var(--color-accent);
    box-shadow: var(--shadow-sm);
    color: var(--color-on-accent);
    font-family: var(--font-body);
    font-size: var(--type-small);
    font-weight: 650;
    text-decoration: none;
    cursor: pointer;
  }
  :global(.pl-button-secondary) { background: var(--color-surface); color: var(--color-ink); }
  :global(.pl-button-danger) { background: var(--color-error); }
  :global(.pl-button-trailing) { justify-content: space-between; }
  :global(.pl-button-full) { width: 100%; }
  /* Hover lifts every variant without changing its colour; secondary text picks up the accent. */
  :global(.pl-button:not(:disabled, [aria-disabled="true"]):is(:hover, [data-state="open"])) { box-shadow: var(--shadow-md); }
  :global(.pl-button-secondary:not(:disabled, [aria-disabled="true"]):is(:hover, [data-state="open"])) { color: var(--color-accent); }
  :global(.pl-button:is(:disabled, [aria-disabled="true"])) { opacity: .7; cursor: default; }
  :global(.pl-button:focus-visible) { outline: 2px solid var(--color-accent); outline-offset: 3px; }
  :global(.pl-button-icon) { font-size: var(--type-body); font-weight: 400; }
</style>
