<script lang="ts">
  import CloudUpload from "@lucide/svelte/icons/cloud-upload";
  import type { Snippet } from "svelte";
  import { m } from "../../paraglide/messages";
  import { uploads, type UploadTarget } from "./uploads.svelte";

  let { target, children }: { target: UploadTarget; children: Snippet } = $props();

  // Dragging over child elements fires enter/leave pairs; counting them keeps the overlay steady.
  let depth = $state(0);

  function carriesFiles(event: DragEvent): boolean {
    return event.dataTransfer?.types.includes("Files") ?? false;
  }

  function enter(event: DragEvent) {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    depth += 1;
  }

  function over(event: DragEvent) {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
  }

  function leave(event: DragEvent) {
    if (carriesFiles(event)) depth = Math.max(0, depth - 1);
  }

  function drop(event: DragEvent) {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    depth = 0;
    const files = [...(event.dataTransfer?.files ?? [])];
    if (files.length) uploads.add(files, target);
  }
</script>

<div class="zone" role="presentation" ondragenter={enter} ondragover={over} ondragleave={leave} ondrop={drop}>
  {@render children()}
  {#if depth > 0}
    <div class="overlay" aria-hidden="true">
      <div class="message">
        <CloudUpload size={40} />
        <p class="title">{m.uploads_drop_title()}</p>
        <p class="where">{m.uploads_drop_target({ target: target.label })}</p>
      </div>
    </div>
  {/if}
</div>

<style>
  .zone { position: relative; height: 100%; }
  .overlay {
    position: fixed;
    inset: 0;
    z-index: var(--z-drop);
    display: grid;
    place-items: center;
    background: var(--color-scrim-light);
    pointer-events: none;
  }
  .message {
    display: grid;
    justify-items: center;
    gap: .35rem;
    padding: 2.25rem 3rem;
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-lg);
    color: var(--color-accent);
  }
  .title { margin: .5rem 0 0; color: var(--color-ink); font-family: var(--font-heading); font-size: var(--type-heading); letter-spacing: var(--tracking-heading); }
  .where { margin: 0; color: var(--color-muted); }
</style>
