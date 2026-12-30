<script module lang="ts">
  import { previewSrc } from "./core";

  type Loaded = { kind: "image"; url: string } | { kind: "text"; text: string } | { kind: "none" };

  // Previews seen in this session; going back and forth through results needs no new request.
  const cache = new Map<string, Promise<Loaded>>();
  // A text preview is the document's beginning; this much fills the pane.
  const TEXT_LENGTH = 1500;

  async function fetchPreview(id: string): Promise<Loaded> {
    try {
      const response = await fetch(previewSrc(id));
      if (!response.ok) return { kind: "none" };
      const type = response.headers.get("content-type") ?? "";
      if (type.startsWith("image/")) return { kind: "image", url: URL.createObjectURL(await response.blob()) };
      if (type.startsWith("text/")) return { kind: "text", text: (await response.text()).slice(0, TEXT_LENGTH) };
      return { kind: "none" };
    } catch {
      return { kind: "none" };
    }
  }

  function load(id: string): Promise<Loaded> {
    let loaded = cache.get(id);
    if (!loaded) {
      loaded = fetchPreview(id);
      cache.set(id, loaded);
    }
    return loaded;
  }
</script>

<script lang="ts">
  import FileText from "@lucide/svelte/icons/file-text";
  import Spinner from "$frontend/lib/ui/Spinner.svelte";
  import { m } from "$frontend/paraglide/messages";

  // Waits while the arrow keys run through the results, then loads the one that stays chosen.
  const DELAY_MS = 90;

  let { id, name }: { id: string; name: string } = $props();
  let shown = $state<{ id: string; preview: Loaded } | null>(null);

  $effect(() => {
    const current = id;
    const timer = setTimeout(() => {
      void load(current).then((preview) => {
        if (current === id) shown = { id: current, preview };
      });
    }, DELAY_MS);
    return () => clearTimeout(timer);
  });
</script>

<figure class="preview" aria-label={m.desktop_preview_label({ name })}>
  {#if !shown || shown.id !== id}
    <div class="placeholder"><Spinner size={18} /></div>
  {:else if shown.preview.kind === "image"}
    <img src={shown.preview.url} alt="" />
  {:else if shown.preview.kind === "text"}
    <pre class="text">{shown.preview.text}</pre>
  {:else}
    <div class="placeholder"><FileText size={28} aria-hidden="true" /><span>{m.desktop_preview_none()}</span></div>
  {/if}
</figure>

<style>
  /* The page lies directly on the card, with room around it for its shadow. */
  .preview {
    height: 100%;
    min-height: 0;
    display: flex;
    align-items: flex-start;
    justify-content: center;
    margin: 0;
    padding: 0 1rem 1.25rem;
  }
  img {
    max-width: 100%;
    max-height: 100%;
    min-width: 0;
    min-height: 0;
    display: block;
    object-fit: contain;
    border-radius: var(--radius-xs);
    box-shadow: var(--shadow-md);
  }
  .text {
    width: 100%;
    height: 100%;
    margin: 0;
    padding: .9rem 1rem;
    overflow: hidden;
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    box-shadow: var(--shadow-md);
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--type-caption);
    line-height: 1.5;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .placeholder { align-self: center; display: grid; justify-items: center; gap: .5rem; color: var(--color-muted); font-size: var(--type-caption); }
</style>
