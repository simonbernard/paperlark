<script lang="ts">
  import type FileText from "@lucide/svelte/icons/file-text";
  import { locale } from "$frontend/lib/i18n.svelte";
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import { m } from "$frontend/paraglide/messages";
  import { message, type LibraryStatus, type LocalChange } from "./core";

  type Props = {
    label: string;
    icon: typeof FileText;
    /** Undefined while loading. */
    item: LibraryStatus | undefined;
  };

  let { label, icon: Icon, item }: Props = $props();
  const id = $props.id();

  const SHOWN = 5;

  /** A change as lines to read: a document's names compared as sets become moves, further
   * names, and removed names. */
  function describe(change: LocalChange): string[] {
    switch (change.kind) {
      case "new_file":
        return [change.copy_of ? m.desktop_sync_change_copy({ path: change.path }) : m.desktop_sync_change_new_file({ path: change.path })];
      case "new_folder":
        return [m.desktop_sync_change_new_folder({ path: change.path })];
      case "folder_moved":
        return [m.desktop_sync_change_moved({ from: change.from, to: change.to })];
      case "folder_deleted":
        return [m.desktop_sync_change_deleted({ path: change.path })];
      case "document": {
        if (!change.after.length) return [m.desktop_sync_change_deleted({ path: change.before[0] })];
        if (change.to_library) {
          const library = change.to_library === "photos" ? m.desktop_search_photos() : m.desktop_search_documents();
          return [m.desktop_sync_change_library({ path: change.after[0], library })];
        }
        const removed = change.before.filter((path) => !change.after.includes(path));
        const added = change.after.filter((path) => !change.before.includes(path));
        const lines = added.map((to, index) =>
          index < removed.length ? m.desktop_sync_change_moved({ from: removed[index], to }) : m.desktop_sync_change_filed_also({ path: to }),
        );
        lines.push(...removed.slice(added.length).map((path) => m.desktop_sync_change_deleted({ path })));
        if (change.edited) lines.push(m.desktop_sync_change_edited({ path: change.after[0] }));
        return lines;
      }
    }
  }

  const lines = $derived(item?.state === "synced" ? item.changes.flatMap(describe) : []);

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
    {#if lines.length}
      <div class="changes">
        <p class="line">{m.desktop_sync_changes({ count: lines.length })}</p>
        <ul>
          {#each lines.slice(0, SHOWN) as line, index (index)}<li>{line}</li>{/each}
          {#if lines.length > SHOWN}<li>{m.desktop_sync_change_more({ count: lines.length - SHOWN })}</li>{/if}
        </ul>
      </div>
    {/if}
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
  .changes { display: grid; gap: .25rem; }
  ul { margin: 0; padding: 0; list-style: none; color: var(--color-muted); font-size: var(--type-small); }
  li { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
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
