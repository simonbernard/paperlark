<script lang="ts">
  import FolderIcon from "@lucide/svelte/icons/folder";
  import FolderOpen from "@lucide/svelte/icons/folder-open";
  import Inbox from "@lucide/svelte/icons/inbox";
  import Plus from "@lucide/svelte/icons/plus";
  import Trash from "@lucide/svelte/icons/trash-2";
  import { untrack } from "svelte";
  import { m } from "../../paraglide/messages";
  import { SvelteSet } from "svelte/reactivity";
  import type { Folders } from "../folders/folders.svelte";
  import IconButton from "../ui/IconButton.svelte";
  import NavItem from "../ui/NavItem.svelte";
  import Note from "../ui/Note.svelte";
  import SectionHeading from "../ui/SectionHeading.svelte";
  import type { RailPlace } from "./navigation";

  type Props = {
    /** The library's folders; its root name labels the top of the tree. */
    folders: Folders;
    /** The entry shown as current; null marks none. */
    place: RailPlace | null;
    onGo: (place: RailPlace) => void;
    /** Whether the library has an inbox entry above its tree. */
    inbox?: boolean;
    /** Collapsed, the rail is a strip of icons; the folder tree only shows when expanded. */
    expanded: boolean;
    /** Opens the new-folder dialog; null creates a top-level folder. */
    onNewFolder: (parentId: string | null) => void;
  };

  let { folders, place, onGo, inbox = true, expanded, onNewFolder }: Props = $props();
  const rootName = $derived(folders.rootName);
  let rootOpen = $state(true);
  const rootHasChildren = $derived(folders.children(null).length > 0);
  // Folders whose subfolders show. The open folder and its ancestors expand whenever the user
  // goes to it, from the rail or anywhere else; collapsing one keeps it closed until then.
  const opened = new SvelteSet<string>();
  const current = $derived(place?.kind === "folder" ? place.id : null);

  $effect(() => {
    const id = current;
    // Ancestors are known once the folders are loaded, e.g. after opening a folder's URL.
    if (!folders.loaded || id === null) return;
    untrack(() => {
      rootOpen = true;
      for (let at: string | null = id; at; at = folders.byId(at)?.parent_id ?? null) opened.add(at);
    });
  });

</script>

{#snippet add(parentId: string | null, name: string)}
  <IconButton label={m.shell_rail_new_folder_in({ name })} size="sm" variant="ghost" onclick={() => onNewFolder(parentId)}>
    <Plus size={16} aria-hidden="true" />
  </IconButton>
{/snippet}

{#snippet branch(parentId: string | null, depth: number)}
  {#each folders.children(parentId) as folder (folder.id)}
    {#snippet nested()}{@render branch(folder.id, depth + 1)}{/snippet}
    {#snippet actions()}{@render add(folder.id, folder.name)}{/snippet}
    <NavItem
      label={folder.name}
      icon={FolderIcon}
      count={folder.document_count}
      {depth}
      active={place?.kind === "folder" && place.id === folder.id}
      bind:open={() => opened.has(folder.id), (open) => (open ? opened.add(folder.id) : opened.delete(folder.id))}
      onclick={() => {
        opened.add(folder.id);
        onGo({ kind: "folder", id: folder.id });
      }}
      children={folders.children(folder.id).length ? nested : undefined}
      {actions}
    />
  {/each}
{/snippet}

{#snippet rootActions()}{@render add(null, rootName)}{/snippet}
{#snippet rootChildren()}{@render branch(null, 1)}{/snippet}

<nav class="rail" aria-label={m.shell_rail_folders()}>
  {#if !expanded}
    <!-- Collapsed, the tree is hidden; its two fixed entries stay reachable as icons. -->
    <ul class="list">
      {#if inbox}
        <NavItem label={m.common_inbox()} icon={Inbox} compact active={place?.kind === "inbox"} onclick={() => onGo({ kind: "inbox" })} />
      {/if}
      <NavItem label={rootName} icon={FolderOpen} compact active={place?.kind === "root" || place?.kind === "folder"} onclick={() => onGo({ kind: "root" })} />
    </ul>
  {/if}
  <div class={["folders", "quiet-scroll", { hidden: !expanded }]}>
    <SectionHeading text={m.shell_rail_folders()} inset />
    {#if folders.error}<div class="note"><Note tone="error">{m.shell_rail_folders_failed()}</Note></div>{/if}
    <ul class="list">
      {#if inbox}
        <NavItem label={m.common_inbox()} icon={Inbox} active={place?.kind === "inbox"} onclick={() => onGo({ kind: "inbox" })} />
      {/if}
      <NavItem
        label={rootName}
        icon={FolderOpen}
        bind:open={rootOpen}
        active={place?.kind === "root"}
        onclick={() => onGo({ kind: "root" })}
        children={rootHasChildren ? rootChildren : undefined}
        actions={rootActions}
      />
    </ul>
  </div>
  <ul class="list bottom">
    <NavItem label={m.common_trash()} icon={Trash} compact={!expanded} active={place?.kind === "trash"} onclick={() => onGo({ kind: "trash" })} />
  </ul>
</nav>

<style>
  .rail { min-height: 0; flex: 1; display: flex; flex-direction: column; gap: .15rem; }
  .list { display: flex; flex-direction: column; gap: .15rem; }
  /* Scrolling clips sideways too; the negative margin keeps the expand arrows, which hang
     into the rail's left padding, inside the visible area. */
  .folders {
    min-height: 0;
    flex: 1;
    margin-left: -1rem;
    padding-left: 1rem;
    overflow-y: auto;
    transition: opacity var(--duration-fast) var(--ease);
  }
  .hidden { visibility: hidden; opacity: 0; }
  .note { margin: .2rem 0 .4rem .7rem; }
  .bottom { margin-top: .75rem; }
</style>
