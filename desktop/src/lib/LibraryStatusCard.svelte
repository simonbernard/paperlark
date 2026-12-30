<script lang="ts">
  import type FileText from "@lucide/svelte/icons/file-text";
  import { locale } from "$frontend/lib/i18n.svelte";
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import { m } from "$frontend/paraglide/messages";
  import { message, type LibraryStatus } from "./core";

  type Props = {
    label: string;
    icon: typeof FileText;
    /** Undefined while loading. */
    item: LibraryStatus | undefined;
  };

  let { label, icon: Icon, item }: Props = $props();
  const id = $props.id();

  function time(seconds: number): string {
    return new Date(seconds * 1000).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }
</script>

<section class="library" aria-labelledby={id}>
  <div class="head">
    <Icon size={18} aria-hidden="true" />
    <h2 {id}>{label}</h2>
  </div>
  {#if !item}
    <Note>…</Note>
  {:else if item.state === "off"}
    <Note>{m.desktop_sync_off()}</Note>
  {:else if item.state === "ready"}
    <Note>{m.desktop_sync_ready()}</Note>
  {:else if item.state === "running"}
    <p class="line">{item.total ? m.desktop_sync_running({ done: item.done, total: item.total }) : m.desktop_sync_starting()}</p>
    <progress max={item.total || 1} value={item.done}></progress>
  {:else if item.state === "synced"}
    <p class="line">{m.desktop_sync_synced({ count: item.documents, time: time(item.checked_at) })}</p>
    {#if item.offline}<Note tone="error">{m.desktop_sync_offline()}</Note>{/if}
    {#if item.skipped.length}
      <Note tone="error">{m.desktop_sync_skipped({ count: item.skipped.length, paths: item.skipped.slice(0, 3).join(", ") })}</Note>
    {/if}
    {#if item.failed.length}
      <Note tone="error">{m.desktop_sync_failed({ count: item.failed.length, names: item.failed.slice(0, 3).join(", ") })}</Note>
    {/if}
  {:else}
    <Alert>{message({ code: item.code, detail: item.detail, params: {} })}</Alert>
  {/if}
</section>

<style>
  .library {
    display: grid;
    gap: .6rem;
    padding: 1rem 1.1rem;
    border-radius: var(--radius-md);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
  }
  .head { display: flex; align-items: center; gap: .5rem; color: var(--color-muted); }
  h2 { margin: 0; color: var(--color-ink); font-size: var(--type-body); font-weight: var(--weight-semibold); }
  .line { margin: 0; font-size: var(--type-small); }
  progress {
    width: 100%;
    height: .45rem;
    appearance: none;
    border: none;
    border-radius: var(--radius-full);
    background: var(--color-surface-muted);
    overflow: hidden;
  }
  progress::-webkit-progress-bar { background: var(--color-surface-muted); }
  progress::-webkit-progress-value { border-radius: var(--radius-full); background: var(--color-accent); transition: width var(--duration-medium) var(--ease); }
  progress::-moz-progress-bar { background: var(--color-accent); }
</style>
