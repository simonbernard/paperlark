<script lang="ts">
  import CircleAlert from "@lucide/svelte/icons/circle-alert";
  import FileText from "@lucide/svelte/icons/file-text";
  import FolderIcon from "@lucide/svelte/icons/folder";
  import FolderPlus from "@lucide/svelte/icons/folder-plus";
  import Settings from "@lucide/svelte/icons/settings-2";
  import Upload from "@lucide/svelte/icons/upload";
  import { untrack } from "svelte";
  import { m } from "../../paraglide/messages";
  import { request, type DocumentItem, type NewFolderGroup } from "../api";
  import FolderPane from "../folders/FolderPane.svelte";
  import { folders } from "../folders/folders.svelte";
  import NewFolderSuggestionPane from "../folders/NewFolderSuggestionPane.svelte";
  import { formatBytes, formatDate } from "../format";
  import { Pager } from "../paging.svelte";
  import { rootName, samePane, type Pane, type Place } from "../shell/navigation";
  import Alert from "../ui/Alert.svelte";
  import type { Crumb } from "../ui/Breadcrumbs.svelte";
  import Chip from "../ui/Chip.svelte";
  import IconButton from "../ui/IconButton.svelte";
  import List from "../ui/List.svelte";
  import ListRow from "../ui/ListRow.svelte";
  import LoadMore from "../ui/LoadMore.svelte";
  import Note from "../ui/Note.svelte";
  import PageHeader from "../ui/PageHeader.svelte";
  import SearchToggle from "../ui/SearchToggle.svelte";
  import Spinner from "../ui/Spinner.svelte";
  import SplitLayout from "../ui/SplitLayout.svelte";
  import UploadPane from "../uploads/UploadPane.svelte";
  import { uploadStatus, uploads } from "../uploads/uploads.svelte";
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
    inbox: m.documents_place_empty_inbox,
    trash: m.documents_place_empty_trash,
    root: m.documents_place_empty_root,
    folder: m.documents_place_empty_folder,
  };
  // Paperlark files documents in the background, so the list and the folder counts refresh
  // on their own while the page is visible.
  const REFRESH_MS = 15000;

  const folder = $derived(place.kind === "folder" ? folders.byId(place.id) : undefined);
  const title = $derived(
    place.kind === "inbox" ? m.common_inbox() : place.kind === "trash" ? m.common_trash() : place.kind === "root" ? rootName() : (folder?.name ?? ""),
  );
  const folderId = $derived(place.kind === "folder" ? place.id : place.kind === "root" ? null : undefined);
  const subfolders = $derived(folderId === undefined ? [] : folders.children(folderId));
  // The library is the top level; inbox, archive, and trash lie side by side in it.
  const crumbs = $derived<Crumb[]>([
    { key: "home", label: m.common_documents(), onclick: () => onOpen({ kind: "home" }) },
    ...(place.kind === "folder"
      ? [
        { key: "root", label: rootName(), onclick: () => onOpen({ kind: "root" }) },
        ...folders.ancestors(place.id).map((ancestor) => ({
          key: ancestor.id, label: ancestor.name, onclick: () => onOpen({ kind: "folder", id: ancestor.id }),
        })),
      ]
      : []),
  ]);

  const pager = new Pager<DocumentItem>(100);
  const documents = $derived(pager.items);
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
  const openSuggestion = $derived.by(() => {
    const open = pane;
    return open?.kind === "new-folder" ? newFolders.find((group) => group.path === open.path) : undefined;
  });
  // Bumped when the open document changed, e.g. moved to the trash.
  let changes = $state(0);
  // Only the open document's changes run the search again, not the periodic refresh.
  let documentChanges = $state(0);
  const searching = $derived(place.q ?? "");
  let list = $state<HTMLUListElement>();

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

  function toggle(next: Pane) {
    onPane(samePane(pane, next) ? null : next);
  }

  // ↑ and ↓ move through the list; the details follow the selection.
  function step(event: KeyboardEvent) {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const index = documents.findIndex((item) => item.id === selected);
    const next = event.key === "ArrowDown" ? Math.min(index + 1, documents.length - 1) : Math.max(index - 1, 0);
    select(documents[next]?.id ?? null);
    list?.querySelectorAll<HTMLButtonElement>("button")[next]?.focus();
  }
</script>

{#snippet details()}
  {#if selected}
    <DocumentPane
      id={selected}
      folderId={place.kind === "folder" ? place.id : undefined}
      onClose={() => onPane(null)}
      onChanged={() => {
        changes += 1;
        documentChanges += 1;
      }}
    />
  {:else if pane?.kind === "upload"}
    <UploadPane
      id={pane.id}
      onClose={() => onPane(null)}
      onFiled={(documentId) => {
        changes += 1;
        onPane({ kind: "document", id: documentId }, true);
      }}
    />
  {:else if openSuggestion}
    <NewFolderSuggestionPane
      suggestion={openSuggestion}
      onClose={() => onPane(null)}
      onDecided={() => {
        onPane(null);
        changes += 1;
      }}
    />
  {:else if folderPaneOpen && place.kind === "folder"}
    <FolderPane
      id={place.id}
      onClose={() => onPane(null)}
      onDeleted={(parentId) => onOpen(parentId ? { kind: "folder", id: parentId } : { kind: "root" })}
    />
  {/if}
{/snippet}

{#snippet tools()}
  {#key place}
    <SearchToggle bind:value={query} label={m.documents_place_search_in({ place: title })} placeholder={m.documents_place_search_in_placeholder({ place: title })} {onSearch} onClear={() => onSearch("")} />
  {/key}
  {#if place.kind !== "trash"}
    <IconButton label={m.documents_place_upload_to({ place: title })} onclick={onUpload}><Upload size={18} aria-hidden="true" /></IconButton>
  {/if}
  {#if place.kind === "folder"}
    <IconButton label={m.documents_place_folder_settings()} pressed={folderPaneOpen} onclick={() => onPane(folderPaneOpen ? null : { kind: "folder" })}>
      <Settings size={18} aria-hidden="true" />
    </IconButton>
  {/if}
{/snippet}

<SplitLayout pane={selected || pane?.kind === "upload" || openSuggestion || (folderPaneOpen && place.kind === "folder") ? details : undefined}>
  <PageHeader {title} {crumbs} description={folder?.description} {tools} />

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
      <section aria-label={m.documents_folders()}>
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
      <section class="suggested" aria-label={m.documents_place_suggested_label()}>
        <span class="suggested-label"><FolderPlus size={16} aria-hidden="true" /> {m.documents_place_suggested()}</span>
        {#each newFolders as group (group.path)}
          <Chip
            size="md"
            tone="raised"
            count={group.documents.length}
            selected={pane?.kind === "new-folder" && pane.path === group.path}
            onclick={() => toggle({ kind: "new-folder", path: group.path })}
          >
            {group.path}
          </Chip>
        {/each}
      </section>
    {/if}

    <section class="documents" aria-label={m.common_documents()} aria-busy={pager.loading}>
      {#if pending.length}
        <List flush label={m.documents_place_processing()}>
          {#each pending as upload (upload.upload_id)}
            <li>
              <ListRow
                tone={upload.state === "failed" ? "error" : "muted"}
                selected={pane?.kind === "upload" && pane.id === upload.upload_id}
                onclick={() => toggle({ kind: "upload", id: upload.upload_id })}
              >
                {#if upload.state === "failed"}<CircleAlert size={20} aria-hidden="true" />{:else}<Spinner size={20} />{/if}
                <span class="name">{upload.original_filename}</span>
                <span class="progress">{uploadStatus(upload)}</span>
              </ListRow>
            </li>
          {/each}
        </List>
      {/if}
      {#if pager.error}
        <Alert>{pager.error}</Alert>
      {:else if !pager.loading && !documents.length && !pending.length}
        <Note size="body">{EMPTY[place.kind]()}</Note>
      {:else if documents.length}
        <List flush bind:ref={list} onkeydown={step}>
          {#each documents as item (item.id)}
            <li>
              <ListRow selected={item.id === selected} onclick={() => select(item.id === selected ? null : item.id)}>
                {#if uploads.versionOf(item.id)?.state === "failed"}<CircleAlert size={20} aria-hidden="true" />{:else if uploads.versionOf(item.id)}<Spinner size={20} />{:else}<FileText size={20} aria-hidden="true" />{/if}
                <span class="name">{item.name}</span>
                {#if item.placed_by === "paperlark"}<Chip title={item.reason ?? undefined}>{m.documents_filed_by_paperlark()}</Chip>{/if}
                {#if uploads.versionOf(item.id)}
                  <span class="progress">{m.documents_new_version({ status: uploadStatus(uploads.versionOf(item.id)!) })}</span>
                {:else}
                  <span class="meta">{formatDate(item.taken_on ?? item.created_at)}</span>
                {/if}
                <span class="meta size">{formatBytes(item.size_bytes)}</span>
              </ListRow>
            </li>
          {/each}
        </List>
        {#if pager.next}<LoadMore onMore={() => void pager.more()} loading={pager.loadingMore} label={m.documents_place_loading_more()} />{/if}
      {/if}
    </section>
  {/if}
</SplitLayout>

<style>
  .folders { display: grid; grid-template-columns: repeat(auto-fill, minmax(13rem, 1fr)); gap: .75rem; }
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
    transition: box-shadow var(--duration-fast) var(--ease);
  }
  .folder:hover { box-shadow: var(--shadow-md); }
  .folder :global(svg) { flex: none; color: var(--color-accent); }
  .folder-name { min-width: 0; flex: 1; overflow: hidden; font-weight: var(--weight-semibold); text-overflow: ellipsis; white-space: nowrap; }
  .count { color: var(--color-muted); font-size: var(--type-caption); font-weight: var(--weight-semibold); }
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
    color: var(--color-on-accent-soft);
    font-size: var(--type-small);
    font-weight: var(--weight-semibold);
  }
  .documents { display: grid; gap: .25rem; }
  .name { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .meta { flex: none; color: var(--color-muted); font-variant-numeric: tabular-nums; }
  .size { width: 5rem; text-align: right; }
  .progress { flex: none; max-width: 45%; overflow: hidden; font-size: var(--type-caption); text-overflow: ellipsis; white-space: nowrap; }
  /* A narrow list, e.g. beside the pane, keeps only name and badge. */
  @container content (max-width: 40rem) { .size { display: none; } }
  @container content (max-width: 32rem) { .meta { display: none; } }
</style>
