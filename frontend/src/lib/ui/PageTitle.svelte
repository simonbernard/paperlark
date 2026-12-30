<script lang="ts">
  type Props = {
    text: string;
    /** Cuts a long title to one line instead of wrapping it. */
    truncate?: boolean;
  };

  let { text, truncate = false }: Props = $props();
</script>

<h1 class={["title", { truncate }]}>{text}</h1>

<style>
  .title {
    min-width: 0;
    margin: 0;
    font-family: var(--font-heading);
    font-size: var(--type-heading);
    font-weight: var(--weight-regular);
    line-height: 1.2;
    letter-spacing: var(--tracking-heading);
  }
  .truncate { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
