<script lang="ts">
  import BrandMark from "./BrandMark.svelte";

  type Props = {
    /** Shows only the mark, e.g. in a collapsed sidebar. */
    compact?: boolean;
    /** sm in the app's rail; md on the sign-in pages. */
    size?: "sm" | "md";
  };

  let { compact = false, size = "md" }: Props = $props();
</script>

<div class={["logo", size]}>
  <BrandMark size="var(--mark)" />
  {#if !compact}<span>paperlark<span class="dot">.</span></span>{/if}
</div>

<style>
  .logo {
    --mark: 2.25rem;
    display: flex;
    align-items: center;
    gap: .65rem;
    font-family: var(--font-heading);
    font-size: var(--type-brand);
    font-weight: var(--weight-semibold);
    letter-spacing: var(--tracking-brand);
  }
  .sm { --mark: var(--control-md); font-size: calc(var(--type-brand) * .85); }
  .dot { color: var(--color-accent-bright); }
</style>
