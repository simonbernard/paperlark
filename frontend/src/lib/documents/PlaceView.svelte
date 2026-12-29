<script lang="ts">
  import ChevronRight from "@lucide/svelte/icons/chevron-right";
  import FileText from "@lucide/svelte/icons/file-text";
  import CircleAlert from "@lucide/svelte/icons/circle-alert";
  import FolderIcon from "@lucide/svelte/icons/folder";
  import FolderPlus from "@lucide/svelte/icons/folder-plus";
  import LoaderCircle from "@lucide/svelte/icons/loader-circle";
  import Settings from "@lucide/svelte/icons/settings-2";
  import Upload from "@lucide/svelte/icons/upload";
  import { untrack } from "svelte";
  import { bytes, request, type DocumentItem, type NewFolderGroup } from "../api";
  import { folders } from "../folders/folders.svelte";
  import { Pager } from "../paging.svelte";
  import { ROOT_NAME, type Pane, type Place } from "../shell/navigation";
  import { uploadStatus, uploads } from "../uploads/uploads.svelte";
  import UploadPane from "../uploads/UploadPane.svelte";
  import FolderPane from "../folders/FolderPane.svelte";
  import NewFolderSuggestionPane from "../folders/NewFolderSuggestionPane.svelte";
  import Alert from "../ui/Alert.svelte";
  import IconButton from "../ui/IconButton.svelte";
  import LoadMore from "../ui/LoadMore.svelte";
  import SearchToggle from "../ui/SearchToggle.svelte";
  import DocumentPane from "./DocumentPane.svelte";
  import SearchResults from "./SearchResults.svelte";

  type Props = {
    place: Exclude<Place, { kind: "home" }>;
    /** The right-hand slot shows one thing at a time; the URL keeps it. */
    pane: Pane | null;
    onOpen: (place: Place) => void;
    /** `replace` swaps the pane without a new history entry. */
    onPane: (pane: Pane | null, replace?: boolean) => void;
    /** Chooses files to upload here. */
    onUpload: () => void;
    /** Searches; the archive and a folder show the results in place, an empty query ends it. */
    onSearch: (query: string) => void;
    /** Leaves a folder search for the whole library. */
    onSearchEverywhere: (query: string) => void;
  };

  let { place, pane, onOpen, onPane, onUpload, onSearch, onSearchEverywhere }: Props = $props();

  const EMPTY = {
    inbox: "Nothing waiting. New uploads stay here while Paperlark names and files them.",
    trash: "The trash is empty.",
    root: "No documents here. Documents that fit no folder land here.",
    folder: "No documents yet. Paperlark adds matching documents by itself.",
  };

  const folder = $derived(place.kind === "folder" ? folders.byId(place.id) : undefined);
  const title = $derived(
    place.kind === "inbox" ? "Inbox" : place.kind === "trash" ? "Trash" : place.kind === "root" ? ROOT_NAME : (folder?.name ?? ""),
  );
  const folderId = $derived(place.kind === "folder" ? place.id : place.kind === "root" ? null : undefined);
  const subfolders = $derived(folderId === undefined ? [] : folders.children(folderId));
  // Ancestors from the top, for the breadcrumb.
  const trail = $derived.by(() => {
    const result = [];
    for (let id = folder?.parent_id; id; id = folders.byId(id)?.parent_id) {
      const ancestor = folders.byId(id);
      if (!ancestor) break;
      result.unshift(ancestor);
    }
    return result;
  });

  const pager = new Pager<DocumentItem>(100);
  const documents = $derived(pager.items);
  const loading = $derived(pager.loading);
  const error = $derived(pager.error);
  let query = $state("");
  const selected = $derived(pane?.kind === "document" ? pane.id : null);
  const folderPaneOpen = $derived(pane?.kind === "folder");

  // Uploads still processed for this place, shown muted above its documents.
  const pending = $derived(
    place.kind === "inbox" ? uploads.bound("inbox")
    : place.kind === "root" ? uploads.bound("root")
    : place.kind === "folder" && folder ? uploads.bound({ folderPath: folder.path })
    : [],
  );

  // Folders Paperlark suggests creating; they concern unfiled documents, so the root shows them.
  let newFolders = $state<NewFolderGroup[]>([]);
  const openSuggestion = $derived(
    pane?.kind === "new-folder" ? newFolders.find((group) => group.path === (pane as { path: string }).path) : undefined,
  );
  // Bumped when the open document changed, e.g. moved to the trash.
  let changes = $state(0);
  // Only the open document's changes run the search again, not the periodic refresh.
  let documentChanges = $state(0);
  const searching = $derived(place.q ?? "");
  let list = $state<HTMLUListElement>();
  // Paperlark files documents in the background, so the list and the folder counts refresh
  // on their own while the page is visible.
  const REFRESH_MS = 15000;
  $effect(() => {
    const timer = setInterval(() => {
      if (document.visibilityState !== "visible") return;
      changes += 1;
      void folders.load();
    }, REFRESH_MS);
    return () => clearInterval(timer);
  });


  function url(): string {
    if (place.kind === "folder") return `/api/folders/${place.id}/documents`;
    if (place.kind === "root") return "/api/documents?open=true";
    // The inbox and the trash would otherwise hold photos too.
    return `/api/documents?${place.kind}=true&library=documents`;
  }

  // Another place starts from its first page; a finished upload, which may have landed here,
  // or a change reloads the list as far as it is shown.
  let shown = "";
  $effect(() => {
    const target = url();
    void uploads.settled;
    void changes;
    untrack(() => {
      if (target === shown) {
        pager.refresh();
      } else {
        shown = target;
        pager.open(target);
      }
    });
  });

  $effect(() => {
    void uploads.settled;
    void changes;
    let current = true;
    if (place.kind === "root") {
      request<NewFolderGroup[]>("/api/suggestions/new-folders")
        .then((groups) => { if (current) newFolders = groups; })
        .catch(() => { if (current) newFolders = []; });
    } else {
      newFolders = [];
    }
    return () => { current = false; };
  });

  $effect(() => {
    query = place.q ?? "";
  });

  // Moving from one document to the next replaces the history entry, so back leaves the list
  // instead of stepping through every document looked at.
  function select(id: string | null) {
    onPane(id ? { kind: "document", id } : null, pane?.kind === "document" && id !== null);
  }

  function toggleFolderPane() {
    onPane(folderPaneOpen ? null : { kind: "folder" });
  }

  function toggle(next: Pane) {
    const same = pane && pane.kind === next.kind && JSON.stringify(pane) === JSON.stringify(next);
    onPane(same ? null : next);
  }

  // ↑ and ↓ move through the list; the details follow the selection.
  function step(event: KeyboardEvent) {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const index = documents.findIndex((item) => item.id === selected);
    const next = event.key === "ArrowDown" ? Math.min(index + 1, documents.length - 1) : Math.max(index - 1, 0);
    select(documents[next]?.id ?? null);
    list?.querySelectorAll<HTMLButtonElement>(".document")[next]?.focus();
  }

  function date(item: DocumentItem): string {
    const value = item.taken_on ?? item.created_at;
    return new Date(value).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  }
</script>

<div class={["layout", { "with-pane": pane }]}>
<div class="view page">
  <header class="header">
    <!-- The library is the top level; inbox, archive, and trash lie side by side in it. -->
    <nav class="trail" aria-label="Folder path">
      <button class="crumb" onclick={() => onOpen({ kind: "home" })}>Documents</button>
      {#if place.kind === "folder"}
        <ChevronRight size={14} aria-hidden="true" />
        <button class="crumb" onclick={() => onOpen({ kind: "root" })}>{ROOT_NAME}</button>
        {#each trail as ancestor (ancestor.id)}
          <ChevronRight size={14} aria-hidden="true" />
          <button class="crumb" onclick={() => onOpen({ kind: "folder", id: ancestor.id })}>{ancestor.name}</button>
        {/each}
      {/if}
    </nav>
    <div class="title-row">
      <div class="title-line">
        <h1 class="title">{title}</h1>
        {#if folder?.description}<p class="description" title={folder.description}>{folder.description}</p>{/if}
      </div>
      <div class="tools">
        {#key place}
          <SearchToggle
            bind:value={query}
            label={`Search in ${title}`}
            placeholder={`Search in ${title}…`}
            onSearch={onSearch}
            onClear={() => onSearch("")}
          />
        {/key}
        {#if place.kind !== "trash"}
          <IconButton label={`Upload to ${title}`} onclick={onUpload}>
            <Upload size={18} aria-hidden="true" />
          </IconButton>
        {/if}
        {#if place.kind === "folder"}
          <IconButton label="Folder settings" pressed={folderPaneOpen} onclick={toggleFolderPane}>
            <Settings size={18} aria-hidden="true" />
          </IconButton>
        {/if}
      </div>
    </div>
  </header>

  {#if searching}
    <SearchResults
      q={searching}
      folder={place.kind === "folder" ? place.id : undefined}
      inbox={place.kind === "inbox"}
      deleted={place.kind === "trash"}
      scopeName={place.kind === "root" ? undefined : title}
      {selected}
      onSelect={select}
      changes={documentChanges}
      onEverywhere={() => onSearchEverywhere(searching)}
    />
  {:else}
  {#if subfolders.length}
    <section aria-label="Folders">
      <ul class="folders">
        {#each subfolders as sub (sub.id)}
          <li>
            <button class="folder" onclick={() => onOpen({ kind: "folder", id: sub.id })}>
              <FolderIcon size={20} aria-hidden="true" />
              <span class="folder-name">{sub.name}</span>
              <span class="count">{sub.document_count}</span>
            </button>
          </li>
        {/each}
      </ul>
    </section>
  {/if}

  {#if newFolders.length}
    <section class="suggested" aria-label="Suggested new folders">
      <span class="suggested-label"><FolderPlus size={16} aria-hidden="true" /> Suggested folders</span>
      {#each newFolders as group (group.path)}
        <button
          class={["chip", { active: pane?.kind === "new-folder" && pane.path === group.path }]}
          onclick={() => toggle({ kind: "new-folder", path: group.path })}
        >
          {group.path} <span class="chip-count">{group.documents.length}</span>
        </button>
      {/each}
    </section>
  {/if}

  <section aria-label="Documents" aria-busy={loading}>
    {#if pending.length}
      <ul class="documents uploads" aria-label="Being processed">
        {#each pending as upload (upload.upload_id)}
          <li>
            <button
              class={["document", "upload", { failed: upload.state === "failed", selected: pane?.kind === "upload" && pane.id === upload.upload_id }]}
              onclick={() => toggle({ kind: "upload", id: upload.upload_id })}
            >
              {#if upload.state === "failed"}<CircleAlert size={20} aria-hidden="true" />{:else}<LoaderCircle class="spin" size={20} aria-hidden="true" />{/if}
              <span class="name">{upload.original_filename}</span>
              <span class="progress">{uploadStatus(upload)}</span>
            </button>
          </li>
        {/each}
      </ul>
    {/if}
    {#if error}
      <Alert>{error}</Alert>
    {:else if !loading && !documents.length && !pending.length}
      <p class="empty">{EMPTY[place.kind]}</p>
    {:else if documents.length}
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <ul class="documents" bind:this={list} onkeydown={step}>
        {#each documents as item (item.id)}
          <li>
            <button
              class={["document", { selected: item.id === selected }]}
              aria-current={item.id === selected ? "true" : undefined}
              onclick={() => select(item.id === selected ? null : item.id)}
            >
              <FileText size={20} aria-hidden="true" />
              <span class="name">{item.name}</span>
              {#if item.membership === "automatic"}
                <span class="badge" title={item.reason ?? undefined}>Filed by Paperlark</span>
              {/if}
              <span class="meta">{date(item)}</span>
              <span class="meta size">{bytes(item.size_bytes)}</span>
            </button>
          </li>
        {/each}
      </ul>
      {#if pager.next}<LoadMore onMore={() => void pager.more()} loading={pager.loadingMore} label="Loading more documents" />{/if}
    {/if}
  </section>
  {/if}
</div>
{#if selected}
  <div class="pane quiet-scroll">
    <DocumentPane
      id={selected}
      folderId={place.kind === "folder" ? place.id : undefined}
      onClose={() => onPane(null)}
      onChanged={() => {
        changes += 1;
        documentChanges += 1;
      }}
    />
  </div>
{:else if pane?.kind === "upload"}
  <div class="pane quiet-scroll">
    <UploadPane
      id={pane.id}
      onClose={() => onPane(null)}
      onFiled={(documentId) => {
        changes += 1;
        onPane({ kind: "document", id: documentId }, true);
      }}
    />
  </div>
{:else if openSuggestion}
  <div class="pane quiet-scroll">
    <NewFolderSuggestionPane
      suggestion={openSuggestion}
      onClose={() => onPane(null)}
      onDecided={() => {
        onPane(null);
        changes += 1;
      }}
    />
  </div>
{:else if folderPaneOpen && place.kind === "folder"}
  <div class="pane quiet-scroll">
    <FolderPane
      id={place.id}
      onClose={() => onPane(null)}
      onDeleted={(parentId) => onOpen(parentId ? { kind: "folder", id: parentId } : { kind: "root" })}
    />
  </div>
{/if}
</div>

<style>
  .layout { min-height: 100%; display: grid; grid-template-columns: minmax(0, 1fr); }
  .with-pane { grid-template-columns: minmax(0, 1fr) clamp(24rem, 40%, 48rem); }
  .view { min-width: 0; display: grid; align-content: start; gap: 1.75rem; }
  /* A panel as tall as the content card (the window minus its margins), so only it scrolls;
     the shadow on its left edge sets it apart from the list. */
  .pane {
    position: sticky;
    top: 0;
    align-self: start;
    height: calc(100vh - 1.5rem);
    overflow-y: auto;
    background: var(--color-surface);
    box-shadow: var(--shadow-side);
  }
  .header { display: grid; gap: .75rem; }
  /* Pulled left by the crumbs' padding, so the first crumb's text lines up with the title. */
  .trail { margin-left: -.3rem; display: flex; flex-wrap: wrap; align-items: center; gap: .25rem; color: var(--color-muted); }
  .crumb {
    padding: .15rem .3rem;
    border: none;
    border-radius: 6px;
    background: none;
    color: var(--color-muted);
    font-family: var(--font-body);
    font-size: var(--type-small);
    cursor: pointer;
  }
  .crumb:hover { color: var(--color-accent); }
  .title {
    margin: 0;
    font-family: var(--font-heading);
    font-size: var(--type-heading);
    font-weight: 400;
    letter-spacing: -.035em;
  }
  .description { min-width: 0; margin: 0; overflow: hidden; color: var(--color-muted); text-overflow: ellipsis; white-space: nowrap; }
  .title-row { min-height: 2.75rem; display: flex; align-items: center; justify-content: space-between; gap: 1rem; }
  .tools { display: flex; align-items: center; gap: .35rem; }
  .title-line { min-width: 0; flex: 1; display: flex; align-items: baseline; gap: 1rem; }
  .title-line .title { flex: none; }
  .folders {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(13rem, 1fr));
    gap: .75rem;
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .folder {
    width: 100%;
    display: flex;
    align-items: center;
    gap: .65rem;
    padding: .85rem 1rem;
    border: none;
    border-radius: var(--radius-md);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--type-small);
    text-align: left;
    cursor: pointer;
    transition: box-shadow .15s ease;
  }
  .folder:hover { box-shadow: var(--shadow-md); }
  .folder :global(svg) { flex: none; color: var(--color-accent); }
  .folder-name { min-width: 0; flex: 1; overflow: hidden; font-weight: 650; text-overflow: ellipsis; white-space: nowrap; }
  .count { color: var(--color-muted); font-size: var(--type-caption); font-weight: 650; }
  /* Rows reach into the page margin by their own padding, so their icons line up with the title. */
  .documents { display: grid; margin: 0 -.9rem; padding: 0; list-style: none; }
  .documents li { list-style: none; }
  .document {
    width: 100%;
    display: flex;
    align-items: center;
    gap: .85rem;
    min-height: 3.25rem;
    padding: 0 .9rem;
    border: none;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--type-small);
    text-align: left;
    cursor: pointer;
  }
  .document:hover { background: var(--color-surface-muted); box-shadow: var(--shadow-sm); }
  .document.selected { background: var(--color-accent-soft); box-shadow: none; }
  .document:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .document :global(svg) { flex: none; color: var(--color-muted); }
  .name { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .badge {
    flex: none;
    padding: .15rem .55rem;
    border-radius: 999px;
    background: var(--color-accent-soft);
    color: var(--color-accent-hover);
    font-size: var(--type-caption);
    font-weight: 650;
  }
  .meta { flex: none; color: var(--color-muted); font-variant-numeric: tabular-nums; }
  .size { width: 5rem; text-align: right; }
  .empty { margin: 0; color: var(--color-muted); }
  /* Uploads still processed: muted until they become documents; failures in the error color. */
  .uploads { margin-bottom: .25rem; }
  .upload { color: var(--color-muted); }
  .upload .name { color: var(--color-muted); }
  .upload :global(.spin) { animation: spin 1.2s linear infinite; }
  .upload.failed, .upload.failed .name, .upload.failed :global(svg) { color: var(--color-error); }
  .progress { flex: none; max-width: 45%; overflow: hidden; font-size: var(--type-caption); text-overflow: ellipsis; white-space: nowrap; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .upload :global(.spin) { animation: none; } }
  .suggested {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: .5rem;
    padding: .65rem .8rem;
    border-radius: var(--radius-md);
    background: var(--color-accent-soft);
  }
  .suggested-label {
    display: inline-flex;
    align-items: center;
    gap: .4rem;
    margin-right: .25rem;
    color: var(--color-accent-hover);
    font-size: var(--type-small);
    font-weight: 650;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: .4rem;
    min-height: 2rem;
    padding: 0 .75rem;
    border: none;
    border-radius: 999px;
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--type-small);
    cursor: pointer;
    transition: box-shadow .15s ease;
  }
  .chip:hover { box-shadow: var(--shadow-md); }
  .chip.active { color: var(--color-accent); font-weight: 650; }
  .chip:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .chip-count { color: var(--color-muted); font-size: var(--type-caption); font-weight: 650; }
  .crumb:focus-visible, .folder:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  @media (max-width: 640px) { .size { display: none; } }
  /* Beside the pane the list is narrow, so it keeps only name and badge. */
  .with-pane .meta { display: none; }
  @media (min-width: 1700px) { .with-pane .meta { display: inline; } }
  /* Narrow screens: the details cover the list instead of sitting next to it. */
  @media (max-width: 900px) {
    .with-pane { grid-template-columns: minmax(0, 1fr); }
    .pane { position: fixed; inset: 0; z-index: 30; height: auto; box-shadow: none; }
  }
  @media (forced-colors: active) { .crumb:focus-visible, .folder:focus-visible { outline: 2px solid; } }
</style>
