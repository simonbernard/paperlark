<script lang="ts">
  import { Button } from "bits-ui";
  import type { Snippet } from "svelte";

  type Props = Button.RootProps & {
    /** Read by assistive technology and shown as a tooltip, since the button shows only an icon. */
    label: string;
    /** A different tooltip, e.g. naming the keyboard shortcut. */
    tooltip?: string;
    children: Snippet;
    /** xs inside chips, sm in dense rows, md in panes and dialogs, lg in toolbars, xl for big arrows. */
    size?: "xs" | "sm" | "md" | "lg" | "xl";
    /** ghost: quiet, in panes; raised: round and lifts on hover, in toolbars; floating: always
        lifted, over full-screen content; overlay: on a photo; inherit: takes the text colour around it. */
    variant?: "ghost" | "raised" | "floating" | "overlay" | "inherit";
    /** Accent for the action a row suggests, e.g. accepting. */
    accent?: boolean;
    /** For buttons that open something, e.g. a pane: whether it is open. */
    pressed?: boolean;
  };

  let {
    label, tooltip = label, children, size = "lg", variant = "raised", accent = false, pressed, ref = $bindable(null), ...rest
  }: Props = $props();
  const rootProps = $derived({ type: "button", ...rest } as Button.RootProps);
  const classes = $derived(
    ["pl-icon-button", size !== "lg" && `pl-icon-button-${size}`, `pl-icon-button-${variant}`, accent && "pl-icon-button-accent"]
      .filter(Boolean).join(" "),
  );
</script>

<!-- Styles: .pl-icon-button in styles/controls.css, since Bits UI renders the element. -->
<Button.Root bind:ref {...rootProps} class={classes} aria-label={label} title={tooltip} aria-pressed={pressed}>
  {@render children()}
</Button.Root>
