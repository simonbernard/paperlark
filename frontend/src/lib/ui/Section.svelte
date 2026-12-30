<script lang="ts">
  import type { Snippet } from "svelte";
  import SectionHeading from "./SectionHeading.svelte";

  type Props = {
    heading?: string;
    level?: 2 | 3;
    children: Snippet;
    /** tight inside panes; loose between the sections of a settings page. */
    spacing?: "tight" | "loose";
    /** callout sets the section apart on an accent tint, e.g. a decision the user needs to make. */
    tone?: "plain" | "callout";
  };

  let { heading, level = 3, children, spacing = "tight", tone = "plain" }: Props = $props();
  const id = $props.id();
</script>

<section class={["section", spacing, tone]} aria-labelledby={heading ? id : undefined}>
  {#if heading}<SectionHeading text={heading} {level} {id} tone={tone === "callout" ? "accent" : "muted"} />{/if}
  {@render children()}
</section>

<style>
  .section { min-width: 0; display: grid; justify-items: stretch; }
  .tight { gap: .5rem; }
  .loose { gap: 1rem; }
  .callout { padding: 1rem; border-radius: var(--radius-md); background: var(--color-accent-soft); }
</style>
