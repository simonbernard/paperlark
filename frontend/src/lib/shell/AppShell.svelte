<script lang="ts">
  import { onMount } from "svelte";
  import { MediaQuery } from "svelte/reactivity";
  import FileText from "@lucide/svelte/icons/file-text";
  import Images from "@lucide/svelte/icons/images";
  import CircleUser from "@lucide/svelte/icons/circle-user";
  import Settings from "@lucide/svelte/icons/settings";
  import DocumentsHome from "../documents/DocumentsHome.svelte";
  import PlaceView from "../documents/PlaceView.svelte";
  import SearchView from "../documents/SearchView.svelte";
  import { folders, photoFolders } from "../folders/folders.svelte";
  import NewFolderDialog from "../folders/NewFolderDialog.svelte";
  import DropZone from "../uploads/DropZone.svelte";
  import UploadTray from "../uploads/UploadTray.svelte";
  import { uploads } from "../uploads/uploads.svelte";
  import type { UploadTarget } from "../uploads/uploads.svelte";
  import PhotosView from "../photos/PhotosView.svelte";
  import Logo from "../ui/Logo.svelte";
  import NavItem from "../ui/NavItem.svelte";
  import SectionHeading from "../ui/SectionHeading.svelte";
  import SegmentedControl from "../ui/SegmentedControl.svelte";
  import AccountPage from "../settings/AccountPage.svelte";
  import WorkspacePage from "../settings/WorkspacePage.svelte";
  import FolderRail from "./FolderRail.svelte";
  import { isPhotoPlace, ROOT_NAME, type Place, type RailPlace } from "./navigation";
  import NotFound from "./NotFound.svelte";
  import { router } from "./router.svelte";

  type Props = {
    onSignedOut: () => void;
  };

  let { onSignedOut }: Props = $props();

  // The router owns what is shown, so the URL and the browser history stay in step.
  onMount(() => {
    void folders.load();
    void photoFolders.load();
    return router.start();
  });
  // Resolves a folder URL once folders are loaded, and follows renames and moves.
  $effect(() => {
    void folders.all;
    void photoFolders.all;
    void router.view;
    router.sync();
  });
  const view = $derived(router.view);
  const library = $derived(isPhotoPlace(view) ? "photos" : "documents");
  // The documents place the rail marks as current; settings and the like mark none.
  const place = $derived<Place>(
    view.kind === "search" || isPhotoPlace(view) || view.kind === "account" || view.kind === "workspace" || view.kind === "missing"
      ? { kind: "home" }
      : view,
  );
  const docsRailPlace = $derived<RailPlace | null>(place.kind === "home" ? null : place);
  const photosRailPlace = $derived<RailPlace | null>(
    view.kind === "photos" ? { kind: "root" }
    : view.kind === "photo-trash" ? { kind: "trash" }
    : view.kind === "photo-folder" ? { kind: "folder", id: view.id }
    : null,
  );

  function goPhotos(next: RailPlace) {
    router.go(
      next.kind === "folder" ? { kind: "photo-folder", id: next.id }
      : next.kind === "trash" ? { kind: "photo-trash" }
      : { kind: "photos" },
    );
  }

  // Every place shows the results within it; the home page searches the whole library.
  function search(q: string) {
    if (view.kind === "root" || view.kind === "folder" || view.kind === "inbox" || view.kind === "trash" || isPhotoPlace(view)) {
      router.go({ ...view, q: q || undefined });
    } else if (q) {
      router.go({ kind: "search", q });
    }
  }

  // Dropped files go where the user is looking: a folder or the root keeps their names,
  // everywhere else in Documents the inbox names and files them.
  const openFolder = $derived(place.kind === "folder" ? folders.byId(place.id) : undefined);
  const openPhotoFolder = $derived(view.kind === "photo-folder" ? photoFolders.byId(view.id) : undefined);
  const target = $derived<UploadTarget>(
    openPhotoFolder ? { library: "photos", folder: openPhotoFolder.path, label: openPhotoFolder.name }
    : library === "photos" ? { library: "photos", label: "Photos" }
    : openFolder ? { library: "documents", folder: openFolder.path, label: openFolder.name }
    : place.kind === "root" ? { library: "documents", label: ROOT_NAME }
    : { library: "documents", inbox: true, label: "Inbox" },
  );

  // Unfinished uploads, from any device, appear in the lists; this keeps them current.
  $effect(() => uploads.start());

  let newFolderOpen = $state(false);
  let newFolderParent = $state<string | null>(null);

  function newFolder(parentId: string | null) {
    newFolderParent = parentId;
    newFolderOpen = true;
  }

  // Wide screens always show the full rail. Narrower ones show a strip of icons that
  // expands over the content while the pointer rests on it or keyboard focus is inside it.
  const wide = new MediaQuery("min-width: 1024px");
  let rail: HTMLElement;
  let hovered = $state(false);
  let focused = $state(false);
  let hoverTimer: ReturnType<typeof setTimeout> | undefined;
  const expanded = $derived(wide.current || hovered || focused);
  const overlay = $derived(!wide.current && expanded);

  function pointerEnter() {
    hoverTimer = setTimeout(() => (hovered = true), 120);
  }

  function pointerLeave() {
    clearTimeout(hoverTimer);
    hovered = false;
  }

  function focusIn(event: FocusEvent) {
    // Only keyboard focus expands; a mouse click would otherwise keep the rail open.
    focused = (event.target as HTMLElement).matches(":focus-visible");
  }

  function focusOut(event: FocusEvent) {
    if (!rail.contains(event.relatedTarget as Node | null)) focused = false;
  }
</script>

<DropZone {target}>
<div class={["shell", { wide: wide.current }]}>
  <div class="rail-slot">
    <aside
      bind:this={rail}
      class={["rail", { expanded, overlay }]}
      aria-label="Navigation"
      onpointerenter={pointerEnter}
      onpointerleave={pointerLeave}
      onfocusin={focusIn}
      onfocusout={focusOut}
    >
      <div class="rail-inner">
        <button class="home" onclick={() => router.go({ kind: "home" })} aria-label="Paperlark home">
          <Logo compact={!expanded} />
        </button>
        <div class="library">
          <SectionHeading text="Library" hidden={!expanded} />
          <SegmentedControl
            bind:value={() => library, (picked) => router.go({ kind: picked === "photos" ? "photos" : "home" })}
            label="Library"
            orientation="vertical"
            compact={!expanded}
            onPick={(picked) => router.go({ kind: picked === "photos" ? "photos" : "home" })}
            options={[
              { value: "documents", label: "Documents", icon: FileText },
              { value: "photos", label: "Photos", icon: Images },
            ]}
          />
        </div>
        <!-- Each library keeps its own rail, so expanded folders don't carry over. -->
        {#if library === "documents"}
          <FolderRail folders={folders} place={docsRailPlace} onGo={(next) => router.go(next)} {expanded} onNewFolder={newFolder} />
        {:else}
          <FolderRail folders={photoFolders} place={photosRailPlace} onGo={goPhotos} inbox={false} {expanded} onNewFolder={newFolder} />
        {/if}
        <div class="account">
          <SectionHeading text="Settings" hidden={!expanded} />
          <ul class="account-list">
            <NavItem label="Account" icon={CircleUser} compact={!expanded} active={view.kind === "account"} onclick={() => router.go({ kind: "account" })} />
            <NavItem label="Workspace" icon={Settings} compact={!expanded} active={view.kind === "workspace"} onclick={() => router.go({ kind: "workspace" })} />
          </ul>
        </div>
      </div>
    </aside>
  </div>

  <main class="main quiet-scroll">
    {#if isPhotoPlace(view)}
      <PhotosView
        place={view}
        pane={router.pane}
        onOpen={(next) => router.go(next)}
        onPane={(next, replace) => router.show(next, replace)}
        onUpload={() => uploads.pick(target)}
        onSearch={search}
      />
    {:else if view.kind === "account"}
      <AccountPage {onSignedOut} />
    {:else if view.kind === "workspace"}
      <WorkspacePage />
    {:else if view.kind === "missing"}
      <NotFound onHome={() => router.go({ kind: "root" })} />
    {:else if view.kind === "home"}
      <DocumentsHome onUpload={() => uploads.pick({ library: "documents", inbox: true, label: "Inbox" })} onSearch={(q) => search(q)} />
    {:else if view.kind === "search"}
      <SearchView {view} pane={router.pane} onSearch={(next) => router.go(next)} onClear={() => router.go({ kind: "home" })} onPane={(next, replace) => router.show(next, replace)} />
    {:else}
      <PlaceView
        place={view}
        pane={router.pane}
        onOpen={(next) => router.go(next)}
        onPane={(next, replace) => router.show(next, replace)}
        onUpload={() => uploads.pick(target)}
        onSearch={search}
        onSearchEverywhere={(q) => router.go({ kind: "search", q })}
      />
    {/if}
  </main>
</div>
</DropZone>
<UploadTray />
<NewFolderDialog
  bind:open={newFolderOpen}
  folders={library === "photos" ? photoFolders : folders}
  parentId={newFolderParent}
  onCreated={(folder) => router.go({ kind: folder.library === "photos" ? "photo-folder" : "folder", id: folder.id })}
/>

<style>
  .shell {
    /* Collapsed: compact items (2.35rem) plus the inner padding on both sides, which must
       leave room for the folder tree's expand arrows when the rail opens over the content. */
    --rail-collapsed: 4.35rem;
    --rail-expanded: 17rem;
    height: 100vh;
    display: grid;
    grid-template-columns: var(--rail-collapsed) 1fr;
  }
  .rail-slot { position: relative; z-index: 20; }
  .rail {
    position: absolute;
    inset: 0 auto 0 0;
    width: var(--rail-collapsed);
    overflow: hidden;
    transition: width .2s ease, box-shadow .2s ease, border-radius .2s ease;
  }
  .shell.wide { grid-template-columns: var(--rail-expanded) 1fr; }
  .rail.expanded { width: var(--rail-expanded); }
  /* Only the overlay on small screens needs its own background. In place, the rail stays
     transparent, so the card's shadow beside it isn't painted over. */
  .rail.overlay { border-radius: 0 var(--radius-lg) var(--radius-lg) 0; background: var(--color-background); box-shadow: var(--shadow-lg); }
  .rail-inner {
    width: 100%;
    min-width: var(--rail-collapsed);
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: 1.75rem;
    padding: 1.6rem 1rem 1rem;
    white-space: nowrap;
  }
  /* Wide screens always show the full rail, so it gets more room on the left. */
  .shell.wide .rail-inner { padding-left: 1.25rem; padding-right: .9rem; }
  .home {
    align-self: flex-start;
    margin-bottom: .5rem;
    padding: .175rem;
    border: none;
    border-radius: var(--radius-sm);
    background: none;
    color: inherit;
    cursor: pointer;
    --type-brand: 1.35rem;
  }
  .home :global(.mark) { width: 2rem; height: 2rem; }
  .home:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .library { display: flex; flex-direction: column; }
  .account { display: flex; flex-direction: column; }
  .account-list { margin: 0; padding: 0; list-style: none; }
  .main {
    min-width: 0;
    min-height: 0;
    margin: .75rem .75rem .75rem 0;
    overflow: auto;
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-lg);
  }
  @media (forced-colors: active) {
    .home:focus-visible { outline: 2px solid; }
    .rail.overlay { outline: 1px solid; }
  }
</style>
