<script lang="ts">
  import LoaderCircle from "@lucide/svelte/icons/loader-circle";

  type Props = {
    /** Asked for the next page once the end of the list comes near. */
    onMore: () => void;
    loading: boolean;
    label?: string;
  };

  let { onMore, loading, label = "Loading more" }: Props = $props();
  let sentinel = $state<HTMLElement>();

  // The next page loads well before the end of the list scrolls into view.
  $effect(() => {
    if (!sentinel) return;
    const more = onMore;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) more();
    }, { rootMargin: "800px 0px" });
    observer.observe(sentinel);
    return () => observer.disconnect();
  });
</script>

<div class="more" bind:this={sentinel}>
  {#if loading}<LoaderCircle class="spin" size={20} aria-label={label} />{/if}
</div>

<style>
  .more { min-height: 3rem; display: grid; place-items: center; color: var(--color-muted); }
  .more :global(.spin) { animation: spin 1.2s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .more :global(.spin) { animation: none; } }
</style>
