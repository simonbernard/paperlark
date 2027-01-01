<script lang="ts">
  import Settings from "@lucide/svelte/icons/settings-2";
  import Upload from "@lucide/svelte/icons/upload";
  import { untrack } from "svelte";
  import { m } from "../../paraglide/messages";
  import type { DocumentItem } from "../api";
  import DocumentPane from "../documents/DocumentPane.svelte";
  import SearchResults from "../documents/SearchResults.svelte";
  import FolderPane from "../folders/FolderPane.svelte";
  import { photoFolders } from "../folders/folders.svelte";
  import { Pager } from "../paging.svelte";
  import { photosRootName, type Pane, type PhotoPlace } from "../shell/navigation";
  import Alert from "../ui/Alert.svelte";
  import type { Crumb } from "../ui/Breadcrumbs.svelte";
  import IconButton from "../ui/IconButton.svelte";
  import Note from "../ui/Note.svelte";
  import PageHeader from "../ui/PageHeader.svelte";
  import SearchToggle from "../ui/SearchToggle.svelte";
  import SplitLayout from "../ui/SplitLayout.svelte";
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
    photos: m.photos_view_empty,
    "photo-folder": m.photos_view_empty_folder,
    "photo-trash": m.photos_view_empty_trash,
  };

  const folder = $derived(place.kind === "photo-folder" ? photoFolders.byId(place.id) : undefined);
  const title = $derived(place.kind === "photo-trash" ? m.common_trash() : place.kind === "photos" ? photosRootName() : (folder?.name ?? ""));
  // The library is the top level, like for documents; the trail ends above the page shown.
  const crumbs = $derived<Crumb[]>([
    { key: "library", label: m.common_photos(), onclick: () => onOpen({ kind: "photos" }) },
    ...(place.kind === "photo-folder"
      ? [
        { key: "photos", label: photosRootName(), onclick: () => onOpen({ kind: "photos" }) },
        ...photoFolders.ancestors(place.id).map((ancestor) => ({
          key: ancestor.id, label: ancestor.name, onclick: () => onOpen({ kind: "photo-folder", id: ancestor.id }),
        })),
      ]
      : []),
  ]);

  const pager = new Pager<DocumentItem>(PAGE);
  let query = $state("");
  // Bumped when the open photo changed, e.g. moved or trashed, and regularly for changes made
  // elsewhere, e.g. on a synced computer.
  let changes = $state(0);
  const REFRESH_MS = 15000;

  $effect(() => {
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") changes += 1;
    }, REFRESH_MS);
    return () => clearInterval(timer);
  });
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

</script>

{#snippet details()}
  {#if selected}
    <DocumentPane id={selected} onClose={() => onPane(null)} onChanged={() => (changes += 1)} onView={() => (viewing = selected)} />
  {:else if pane?.kind === "upload"}
    <UploadPane
      id={pane.id}
      onClose={() => onPane(null)}
      onFiled={(documentId) => {
        changes += 1;
        onPane({ kind: "photo", id: documentId }, true);
      }}
    />
  {:else if pane?.kind === "folder" && place.kind === "photo-folder"}
    <FolderPane
      id={place.id}
      folders={photoFolders}
      onClose={() => onPane(null)}
      onDeleted={(parentId) => onOpen(parentId ? { kind: "photo-folder", id: parentId } : { kind: "photos" })}
    />
  {/if}
{/snippet}

{#snippet tools()}
  {#key place}
    <SearchToggle bind:value={query} label={m.photos_view_search_in({ place: title })} placeholder={m.photos_view_search_in_placeholder({ place: title })} {onSearch} onClear={() => onSearch("")} />
  {/key}
  {#if place.kind !== "photo-trash"}
    <IconButton label={m.photos_view_upload_to({ place: title })} onclick={onUpload}><Upload size={18} aria-hidden="true" /></IconButton>
  {/if}
  {#if place.kind === "photo-folder"}
    <IconButton label={m.photos_view_folder_settings()} pressed={pane?.kind === "folder"} onclick={() => onPane(pane?.kind === "folder" ? null : { kind: "folder" })}>
      <Settings size={18} aria-hidden="true" />
    </IconButton>
  {/if}
{/snippet}

<SplitLayout
  width="wide"
  pane={selected || pane?.kind === "upload" || (pane?.kind === "folder" && place.kind === "photo-folder") ? details : undefined}
>
  <PageHeader {title} {crumbs} {tools} />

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
    <section aria-label={m.common_photos()} aria-busy={pager.loading}>
      {#if pager.error}
        <Alert>{pager.error}</Alert>
      {:else if !pager.loading && !pager.items.length && !pending.length}
        <Note size="body">{EMPTY[place.kind]()}</Note>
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
</SplitLayout>
