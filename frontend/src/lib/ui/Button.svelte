<script lang="ts">
  import { Button } from "bits-ui";
  import type { Snippet } from "svelte";
  import type { IconComponent } from "./types";

  type Props = Button.RootProps & {
    children: Snippet;
    /** Shown before the label. */
    icon?: IconComponent;
    /** Shown at the far end, e.g. an arrow; hidden from assistive technology. */
    trailing?: Snippet;
    fullWidth?: boolean;
    /** Secondary for actions beside a primary one, danger for deleting, link for a button inside text. */
    variant?: "primary" | "secondary" | "danger" | "link";
  };

  let { children, icon: Icon, trailing, fullWidth = false, variant = "primary", ref = $bindable(null), ...rest }: Props = $props();
  // A native button defaults to "submit"; a caller's type wins, and Bits UI drops it for links.
  const rootProps = $derived({ type: "button", ...rest } as Button.RootProps);
  const classes = $derived(
    ["pl-button", variant !== "primary" && `pl-button-${variant}`, fullWidth && "pl-button-full", trailing && "pl-button-trailing"]
      .filter(Boolean).join(" "),
  );
</script>

<!-- Styles: .pl-button in styles/controls.css, since Bits UI renders the element. -->
<Button.Root bind:ref {...rootProps} class={classes}>
  <span class="pl-button-label">{#if Icon}<Icon size={16} aria-hidden="true" />{/if}{@render children()}</span>
  {#if trailing}<span class="pl-button-icon" aria-hidden="true">{@render trailing()}</span>{/if}
</Button.Root>
