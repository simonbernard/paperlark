<script lang="ts">
  import { m } from "../../paraglide/messages";
  import Spinner from "./Spinner.svelte";

  type Props = {
    /** Asked for the next page once the end of the list comes near. */
    onMore: () => void;
    loading: boolean;
    label?: string;
  };

  let { onMore, loading, label }: Props = $props();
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
  {#if loading}<Spinner size={20} label={label ?? m.ui_load_more_loading()} />{/if}
</div>

<style>
  .more { min-height: 3rem; display: grid; place-items: center; color: var(--color-muted); }
</style>
