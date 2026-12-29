<script lang="ts">
  import ChevronRight from "@lucide/svelte/icons/chevron-right";
  import Settings from "@lucide/svelte/icons/settings-2";
  import Upload from "@lucide/svelte/icons/upload";
  import { untrack } from "svelte";
  import type { DocumentItem } from "../api";
  import DocumentPane from "../documents/DocumentPane.svelte";
  import SearchResults from "../documents/SearchResults.svelte";
  import FolderPane from "../folders/FolderPane.svelte";
  import { photoFolders } from "../folders/folders.svelte";
  import { Pager } from "../paging.svelte";
  import { PHOTOS_ROOT_NAME, type Pane, type PhotoPlace } from "../shell/navigation";
  import Alert from "../ui/Alert.svelte";
  import IconButton from "../ui/IconButton.svelte";
  import SearchToggle from "../ui/SearchToggle.svelte";
  import UploadPane from "../uploads/UploadPane.svelte";
  import { uploads } from "../uploads/uploads.svelte";
  import PhotoGrid, { type Tile } from "./PhotoGrid.svelte";

  type Props = {
    place: PhotoPlace;
    /** The right-hand slot shows one thing at a time; the URL keeps it. */
    pane: Pane | null;
    onOpen: (place: PhotoPlace) => void;
    /** `replace` swaps the pane without a new history entry. */
    onPane: (pane: Pane | null, replace?: boolean) => void;
    /** Chooses photos to upload here. */
    onUpload: () => void;
    /** Searches within the place; an empty query ends it. */
    onSearch: (query: string) => void;
  };

  let { place, pane, onOpen, onPane, onUpload, onSearch }: Props = $props();

  // The API allows up to 200 per page; a screenful or two of thumbnails.
  const PAGE = 120;
  const EMPTY = {
    photos: "No photos yet. Drop photos here or upload them; each goes into the folder of the month it was taken.",
    "photo-folder": "No photos in this folder.",
    "photo-trash": "The trash is empty.",
  };

  const folder = $derived(place.kind === "photo-folder" ? photoFolders.byId(place.id) : undefined);
  const title = $derived(place.kind === "photo-trash" ? "Trash" : place.kind === "photos" ? PHOTOS_ROOT_NAME : (folder?.name ?? ""));
  // Ancestors from the top, for the breadcrumb.
  const trail = $derived.by(() => {
    const result = [];
    for (let id = folder?.parent_id; id; id = photoFolders.byId(id)?.parent_id) {
      const ancestor = photoFolders.byId(id);
      if (!ancestor) break;
      result.unshift(ancestor);
    }
    return result;
  });

  const pager = new Pager<DocumentItem>(PAGE);
  let query = $state("");
  // Bumped when the open photo changed, e.g. moved or trashed.
  let changes = $state(0);
  // The photo open in the full-screen viewer, from a tile or from the pane's preview.
  let viewing = $state<string | null>(null);

  const searching = $derived(place.q ?? "");
  const selected = $derived(pane?.kind === "photo" ? pane.id : null);
  const tiles = $derived<Tile[]>(
    pager.items.map((item) => ({ id: item.id, name: item.name, day: item.taken_on, preview: item.preview_path !== null })),
  );
  const pending = $derived(
    place.kind === "photos" ? uploads.photos(null)
    : place.kind === "photo-folder" && folder ? uploads.photos(folder.path)
    : [],
  );

  function url(): string {
    if (place.kind === "photo-trash") return "/api/documents?trash=true&library=photos";
    return place.kind === "photo-folder" ? `/api/media?folder_id=${place.id}` : "/api/media";
  }

  // Another place starts from its first page. A finished upload or a change to the open photo
  // may concern this place, so it reloads as far as it is shown, with the folders: uploads
  // create date folders, and moves change their counts.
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
      void photoFolders.load();
    });
  });

  $effect(() => {
    query = place.q ?? "";
  });

  // Moving from one photo to the next replaces the history entry, so back leaves the gallery
  // instead of stepping through every photo looked at.
  function select(id: string | null) {
    onPane(id ? { kind: "photo", id } : null, pane?.kind === "photo" && id !== null);
  }

  function toggleFolderPane() {
    onPane(pane?.kind === "folder" ? null : { kind: "folder" });
  }
</script>

<div class={["layout", { "with-pane": pane }]}>
<div class="view page">
  <header class="header">
    <!-- Every photo page has the trail, so the title sits at the same height everywhere. -->
    <nav class="trail" aria-label="Folder path">
      <button class="crumb" aria-current={place.kind === "photos" ? "page" : undefined} onclick={() => onOpen({ kind: "photos" })}>{PHOTOS_ROOT_NAME}</button>
      {#each trail as ancestor (ancestor.id)}
        <ChevronRight size={14} aria-hidden="true" />
        <button class="crumb" onclick={() => onOpen({ kind: "photo-folder", id: ancestor.id })}>{ancestor.name}</button>
      {/each}
      {#if place.kind !== "photos"}
        <ChevronRight size={14} aria-hidden="true" />
        <span class="crumb current" aria-current="page">{title}</span>
      {/if}
    </nav>
    <div class="title-row">
      <h1 class="title">{title}</h1>
      <div class="tools">
        {#key place}
          <SearchToggle
            bind:value={query}
            label={`Search in ${title}`}
            placeholder={`Search in ${title}…`}
            {onSearch}
            onClear={() => onSearch("")}
          />
        {/key}
        {#if place.kind !== "photo-trash"}
          <IconButton label={`Upload to ${title}`} onclick={onUpload}>
            <Upload size={18} aria-hidden="true" />
          </IconButton>
        {/if}
        {#if place.kind === "photo-folder"}
          <IconButton label="Folder settings" pressed={pane?.kind === "folder"} onclick={toggleFolderPane}>
            <Settings size={18} aria-hidden="true" />
          </IconButton>
        {/if}
      </div>
    </div>
  </header>

  {#if searching}
    <SearchResults
      q={searching}
      library="photos"
      folder={place.kind === "photo-folder" ? place.id : undefined}
      deleted={place.kind === "photo-trash"}
      scopeName={place.kind === "photos" ? undefined : title}
      {selected}
      onSelect={select}
      {changes}
      bind:viewing
      onEverywhere={() => onOpen({ kind: "photos", q: searching })}
    />
  {:else}
    <section aria-label="Photos" aria-busy={pager.loading}>
      {#if pager.error}
        <Alert>{pager.error}</Alert>
      {:else if !pager.loading && !pager.items.length && !pending.length}
        <p class="empty">{EMPTY[place.kind]}</p>
      {:else}
        <PhotoGrid
          items={tiles}
          {pending}
          timeline={place.kind !== "photo-trash"}
          {selected}
          bind:viewing
          selectedUpload={pane?.kind === "upload" ? pane.id : null}
          onSelect={select}
          onUpload={(id) => onPane(pane?.kind === "upload" && pane.id === id ? null : { kind: "upload", id })}
          onMore={() => void pager.more()}
          hasMore={pager.next !== null}
          loading={pager.loadingMore}
        />
      {/if}
    </section>
  {/if}
</div>
{#if selected}
  <div class="pane quiet-scroll">
    <DocumentPane id={selected} onClose={() => onPane(null)} onChanged={() => (changes += 1)} onView={() => (viewing = selected)} />
  </div>
{:else if pane?.kind === "upload"}
  <div class="pane quiet-scroll">
    <UploadPane
      id={pane.id}
      onClose={() => onPane(null)}
      onFiled={(documentId) => {
        changes += 1;
        onPane({ kind: "photo", id: documentId }, true);
      }}
    />
  </div>
{:else if pane?.kind === "folder" && place.kind === "photo-folder"}
  <div class="pane quiet-scroll">
    <FolderPane
      id={place.id}
      folders={photoFolders}
      onClose={() => onPane(null)}
      onDeleted={(parentId) => onOpen(parentId ? { kind: "photo-folder", id: parentId } : { kind: "photos" })}
    />
  </div>
{/if}
</div>

<style>
  .layout { min-height: 100%; display: grid; grid-template-columns: minmax(0, 1fr); }
  .with-pane { grid-template-columns: minmax(0, 1fr) clamp(24rem, 40%, 48rem); }
  /* Thumbnails use the width a list of documents leaves empty. */
  .view { --page-width: 96rem; min-width: 0; display: grid; align-content: start; gap: 1.5rem; }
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
  .crumb.current, .crumb[aria-current="page"] { color: var(--color-ink); }
  .crumb.current:hover { color: var(--color-ink); }
  .crumb:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .title-row { min-height: 2.75rem; display: flex; align-items: center; justify-content: space-between; gap: 1rem; }
  .title {
    min-width: 0;
    margin: 0;
    overflow: hidden;
    font-family: var(--font-heading);
    font-size: var(--type-heading);
    font-weight: 400;
    letter-spacing: -.035em;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tools { display: flex; align-items: center; gap: .35rem; }
  .empty { margin: 0; color: var(--color-muted); }
  @media (max-width: 900px) {
    .with-pane { grid-template-columns: minmax(0, 1fr); }
    .pane { position: fixed; inset: 0; z-index: 30; height: auto; box-shadow: none; }
  }
  @media (forced-colors: active) { .crumb:focus-visible { outline: 2px solid; } }
</style>
