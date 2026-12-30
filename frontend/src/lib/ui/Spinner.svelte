<script lang="ts">
  import LoaderCircle from "@lucide/svelte/icons/loader-circle";

  type Props = {
    size?: number;
    /** Read by assistive technology; without it the spinner is decoration. */
    label?: string;
  };

  let { size = 18, label }: Props = $props();
</script>

<span class="spinner" role={label ? "img" : undefined} aria-label={label} aria-hidden={label ? undefined : "true"}>
  <LoaderCircle {size} aria-hidden="true" />
</span>

<style>
  .spinner { display: inline-grid; flex: none; place-items: center; animation: spin 1.2s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spinner { animation: none; } }
</style>
