<script lang="ts">
  type Props = {
    text: string;
    /** The heading level within the page's outline. */
    level?: 2 | 3;
    /** accent inside an accent callout. */
    tone?: "muted" | "accent";
    /** Lines up with the labels of navigation rows, e.g. in the rail. */
    inset?: boolean;
    /** Keeps its space but is not shown, e.g. in a collapsed sidebar, so groups stay apart. */
    hidden?: boolean;
    id?: string;
  };

  let { text, level = 2, tone = "muted", inset = false, hidden = false, id }: Props = $props();
</script>

<!-- Small capitals above a group: rail sections, pane sections, settings sections. -->
<svelte:element this={`h${level}`} {id} class={["heading", tone, { inset, hidden }]}>{text}</svelte:element>

<style>
  .heading {
    margin: 0;
    overflow: hidden;
    font-size: var(--type-caption);
    font-weight: var(--weight-bold);
    letter-spacing: var(--tracking-caps);
    text-transform: uppercase;
    white-space: nowrap;
    text-overflow: ellipsis;
  }
  .muted { color: var(--color-muted); }
  .accent { color: var(--color-on-accent-soft); }
  .inset { margin: 0 0 .35rem .7rem; }
  .hidden { visibility: hidden; }
</style>
