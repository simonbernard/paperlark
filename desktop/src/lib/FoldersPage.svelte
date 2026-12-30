<script lang="ts">
  import FileText from "@lucide/svelte/icons/file-text";
  import Images from "@lucide/svelte/icons/images";
  import { homeDir } from "@tauri-apps/api/path";
  import { open } from "@tauri-apps/plugin-dialog";
  import type { Library } from "$frontend/lib/api";
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import Button from "$frontend/lib/ui/Button.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import Spinner from "$frontend/lib/ui/Spinner.svelte";
  import { m } from "$frontend/paraglide/messages";
  import { loadSyncFolders, message, removeSyncFolder, setSyncFolder, type SyncFolders } from "./core";
  import Page from "./Page.svelte";

  let folders = $state<SyncFolders | null>(null);
  let home = $state("");
  let checking = $state<Library | null>(null);
  let errors = $state<Partial<Record<Library, string>>>({});

  loadSyncFolders().then((loaded) => (folders = loaded)).catch(() => (folders = { documents: null, photos: null }));
  homeDir().then((path) => (home = path.replace(/[\\/]$/, ""))).catch(() => {});

  const rows = $derived([
    { library: "documents" as const, label: m.desktop_search_documents(), icon: FileText, hint: m.desktop_folders_hint_documents() },
    { library: "photos" as const, label: m.desktop_search_photos(), icon: Images, hint: m.desktop_folders_hint_photos() },
  ]);

  function pathOf(library: Library): string | null {
    return folders?.[library] ?? null;
  }

  /** The home folder as "~", as people read paths. */
  function shown(path: string): string {
    return home && path.startsWith(home) ? `~${path.slice(home.length)}` : path;
  }

  async function choose(library: Library) {
    const picked = await open({
      directory: true,
      title: library === "photos" ? m.desktop_folders_pick_photos() : m.desktop_folders_pick_documents(),
      defaultPath: folders?.[library] ?? home ?? undefined,
    });
    if (typeof picked !== "string") return;
    checking = library;
    errors = { ...errors, [library]: undefined };
    try {
      folders = await setSyncFolder(library, picked);
    } catch (caught) {
      errors = { ...errors, [library]: message(caught) };
    } finally {
      checking = null;
    }
  }

  async function remove(library: Library) {
    errors = { ...errors, [library]: undefined };
    try {
      folders = await removeSyncFolder(library);
    } catch (caught) {
      errors = { ...errors, [library]: message(caught) };
    }
  }
</script>

<Page title={m.desktop_nav_folders()}>
  <Note size="body">{m.desktop_folders_lead()}</Note>
  {#each rows as row (row.library)}
    <section class="folder" aria-labelledby={`folder-${row.library}`}>
      <div class="head">
        <row.icon size={18} aria-hidden="true" />
        <h2 id={`folder-${row.library}`}>{row.label}</h2>
      </div>
      {#if pathOf(row.library)}
        <p class="path" title={pathOf(row.library)}>{shown(pathOf(row.library) ?? "")}</p>
      {:else}
        <Note>{m.desktop_folders_none()}</Note>
      {/if}
      {#if errors[row.library]}<Alert>{errors[row.library]}</Alert>{/if}
      <div class="actions">
        {#if checking === row.library}
          <span class="checking"><Spinner size={16} /> {m.desktop_folders_checking()}</span>
        {:else}
          <Button variant="secondary" disabled={!folders || checking !== null} onclick={() => void choose(row.library)}>
            {pathOf(row.library) ? m.desktop_folders_change() : m.desktop_folders_choose()}
          </Button>
          {#if pathOf(row.library)}
            <button class="quiet" disabled={checking !== null} onclick={() => void remove(row.library)}>{m.desktop_folders_remove()}</button>
          {/if}
        {/if}
      </div>
      <Note size="caption">{row.hint}</Note>
    </section>
  {/each}
</Page>

<style>
  .folder {
    display: grid;
    gap: .6rem;
    padding: 1rem 1.1rem;
    border-radius: var(--radius-md);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
  }
  .head { display: flex; align-items: center; gap: .5rem; color: var(--color-muted); }
  h2 { margin: 0; color: var(--color-ink); font-size: var(--type-body); font-weight: var(--weight-semibold); }
  .path { margin: 0; overflow: hidden; font-size: var(--type-small); text-overflow: ellipsis; white-space: nowrap; }
  .actions { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem 1rem; }
  /* Rarely needed and turns something off: present, but not inviting. */
  .quiet {
    padding: .2rem .3rem;
    border: none;
    border-radius: var(--radius-xs);
    background: transparent;
    color: var(--color-muted);
    font: inherit;
    font-size: var(--type-caption);
    cursor: pointer;
    transition: color var(--duration-fast) var(--ease);
  }
  .quiet:hover:not(:disabled) { color: var(--color-error); }
  .quiet:disabled { cursor: default; opacity: .6; }
  .checking { display: inline-flex; align-items: center; gap: .5rem; color: var(--color-muted); font-size: var(--type-small); }
</style>
