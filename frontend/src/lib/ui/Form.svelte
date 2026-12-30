<script lang="ts">
  import { tick, type Snippet } from "svelte";

  type Props = {
    /** Runs on submit; fields it marks invalid get focus afterwards, the first one. */
    onsubmit: () => void | Promise<void>;
    children: Snippet;
    /** The space between fields. */
    spacing?: "tight" | "normal";
    ref?: HTMLFormElement;
  };

  let { onsubmit, children, spacing = "normal", ref = $bindable() }: Props = $props();

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    await onsubmit();
    await tick();
    ref?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }
</script>

<!-- novalidate: the fields show our own messages instead of the browser's validation bubbles. -->
<form bind:this={ref} class={["form", spacing]} novalidate onsubmit={submit}>{@render children()}</form>

<style>
  .form { display: grid; }
  .tight { gap: .75rem; }
  .normal { gap: 1.25rem; }
</style>
