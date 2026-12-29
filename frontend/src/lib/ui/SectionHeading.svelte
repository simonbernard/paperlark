<script lang="ts">
  type Props = {
    text: string;
    /** Keeps its space but is not shown, e.g. in a collapsed sidebar, so groups stay apart. */
    hidden?: boolean;
  };

  let { text, hidden = false }: Props = $props();
</script>

<h2 class={["heading", { hidden }]}>{text}</h2>

<style>
  .heading {
    margin: 0 0 .35rem .7rem;
    overflow: hidden;
    color: var(--color-muted);
    font-size: var(--type-caption);
    font-weight: 700;
    letter-spacing: .14em;
    text-transform: uppercase;
    white-space: nowrap;
  }
  .hidden { visibility: hidden; }
</style>
