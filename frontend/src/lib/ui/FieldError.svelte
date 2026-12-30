<script lang="ts">
  let { id, text }: { id: string; text: string } = $props();
</script>

<p {id} class="error">
  <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="8" /><path d="M8 4.5v4.2M8 11.2v.3" /></svg>
  {text}
</p>

<style>
  .error {
    display: flex;
    align-items: flex-start;
    gap: .45rem;
    margin: 0;
    color: var(--color-error);
    font-size: var(--type-small);
    line-height: 1.4;
  }
  svg { width: 1rem; flex: none; margin-top: .1rem; }
  circle { fill: var(--color-error); }
  path { stroke: var(--color-error-soft); stroke-width: 1.8; stroke-linecap: round; }
</style>
