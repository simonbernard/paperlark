<script lang="ts">
  /** Compact shows only the mark, e.g. in a collapsed sidebar. */
  let { compact = false }: { compact?: boolean } = $props();
</script>

<div class="logo">
  <span class="mark" aria-hidden="true">
    <svg viewBox="0 0 32 32" fill="none">
      <path d="M9 6h10l4 4v16H9V6Z" />
      <path d="M19 6v5h4M13 16h6M13 20h6" />
    </svg>
  </span>
  {#if !compact}<span>paperlark<span class="dot">.</span></span>{/if}
</div>

<style>
  .logo {
    display: flex;
    align-items: center;
    gap: .65rem;
    font-family: var(--font-heading);
    font-size: var(--type-brand);
    font-weight: 600;
    letter-spacing: -.06em;
  }
  .dot { color: var(--color-accent-bright); }
  .mark {
    width: 2.25rem;
    height: 2.25rem;
    display: grid;
    place-items: center;
    border-radius: var(--radius-sm);
    background: var(--color-accent);
  }
  svg {
    width: 1.5rem;
    stroke: var(--color-on-accent);
    stroke-width: 1.5;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
</style>
