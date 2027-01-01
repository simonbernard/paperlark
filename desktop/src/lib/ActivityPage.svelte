<script lang="ts">
  import ArrowDownToLine from "@lucide/svelte/icons/arrow-down-to-line";
  import ArrowUpFromLine from "@lucide/svelte/icons/arrow-up-from-line";
  import FolderInput from "@lucide/svelte/icons/folder-input";
  import FolderOpen from "@lucide/svelte/icons/folder-open";
  import Globe from "@lucide/svelte/icons/globe";
  import Trash from "@lucide/svelte/icons/trash-2";
  import { listen } from "@tauri-apps/api/event";
  import { onMount } from "svelte";
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import IconButton from "$frontend/lib/ui/IconButton.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import type { Library } from "$frontend/lib/api";
  import { locale } from "$frontend/lib/i18n.svelte";
  import { m } from "$frontend/paraglide/messages";
  import { loadActivity, message, openResult, reveal, type ActivityEntry, type Happened } from "./core";
  import Page from "./Page.svelte";

  let entries = $state<ActivityEntry[] | null>(null);
  const rows = $derived(
    (entries ?? []).map((entry) => ({
      ...entry,
      ...KINDS[entry.kind],
      gone: entry.kind === "deleted" || entry.kind === "removed",
    })),
  );
  let error = $state("");

  const KINDS: Record<Happened, { text: () => string; icon: typeof Globe }> = {
    uploaded: { text: m.desktop_activity_uploaded, icon: ArrowUpFromLine },
    sent: { text: m.desktop_activity_sent, icon: ArrowUpFromLine },
    moved: { text: m.desktop_activity_moved, icon: FolderInput },
    deleted: { text: m.desktop_activity_deleted, icon: Trash },
    downloaded: { text: m.desktop_activity_downloaded, icon: ArrowDownToLine },
    updated: { text: m.desktop_activity_updated, icon: ArrowDownToLine },
    placed: { text: m.desktop_activity_placed, icon: FolderInput },
    removed: { text: m.desktop_activity_removed, icon: Trash },
  };

  async function load() {
    try {
      entries = await loadActivity();
      error = "";
    } catch (caught) {
      error = message(caught);
    }
  }

  // Every round may have added entries.
  onMount(() => {
    void load();
    const unlisten = listen("sync-status", () => void load());
    return () => void unlisten.then((stop) => stop());
  });

  function label(library: Library): string {
    return library === "documents" ? m.desktop_search_documents() : m.desktop_search_photos();
  }

  function folder(library: Library, path: string): string {
    const parts = path.split("/").slice(0, -1);
    return parts.length ? parts.join(" / ") : label(library);
  }

  /** The time today, else the day and time. */
  function when(seconds: number): string {
    const date = new Date(seconds * 1000);
    const today = date.toDateString() === new Date().toDateString();
    return today
      ? date.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" })
      : date.toLocaleString(locale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  }

  async function run(action: () => Promise<void>) {
    try {
      await action();
    } catch (caught) {
      error = message(caught);
    }
  }
</script>

<Page title={m.desktop_nav_activity()}>
  {#if error}<Alert>{error}</Alert>{/if}
  {#if entries && !entries.length}
    <Note>{m.desktop_activity_none()}</Note>
  {:else if entries}
    <ul class="entries">
      {#each rows as entry, index (index)}
        <li class="entry">
          <entry.icon size={16} aria-hidden="true" />
          <div class="text">
            <span class="name">{entry.path.split("/").pop()}</span>
            <Note size="caption">{entry.text()} · {folder(entry.library, entry.path)} · {when(entry.at)}</Note>
          </div>
          {#if !entry.gone}
            <div class="buttons">
              <IconButton label={m.desktop_show_in_folder()} size="md" variant="ghost" onclick={() => run(() => reveal(entry.library, entry.path))}>
                <FolderOpen size={16} aria-hidden="true" />
              </IconButton>
              {#if entry.document}
                <IconButton label={m.desktop_open_in_web()} size="md" variant="ghost" onclick={() => run(() => openResult(entry.document ?? "", entry.library))}>
                  <Globe size={16} aria-hidden="true" />
                </IconButton>
              {/if}
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</Page>

<style>
  .entries {
    display: grid;
    margin: 0;
    padding: .4rem 1.1rem;
    list-style: none;
    border-radius: var(--radius-md);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
  }
  .entry { display: flex; align-items: center; gap: .75rem; padding: .55rem 0; border-top: 1px solid var(--color-line); color: var(--color-muted); }
  .entry:first-child { border-top: none; }
  .text { display: grid; gap: .1rem; min-width: 0; flex: 1; color: var(--color-ink); }
  .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--type-small); font-weight: var(--weight-medium); }
  .buttons { display: flex; gap: .25rem; }
</style>
