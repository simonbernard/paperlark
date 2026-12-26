<script lang="ts">
  import { onMount } from "svelte";
  import {
    bytes, message, request, send,
    type DocumentDetail, type DocumentItem, type Folder, type NewFolderGroup, type Suggestion,
  } from "./api";

  type View = { kind: "inbox" | "open" | "trash" } | { kind: "folder"; id: string };

  let folders = $state<Folder[]>([]);
  let view = $state<View>({ kind: "open" });
  let items = $state<DocumentItem[]>([]);
  let newFolders = $state<NewFolderGroup[]>([]);
  let selected = $state<DocumentDetail | null>(null);
  let error = $state<string | null>(null);
  let newFolder = $state("");
  let folderDescription = $state("");
  let rename = $state("");
  let addTo = $state("");

  const current = $derived(view.kind === "folder" ? folders.find((item) => item.id === (view as { id: string }).id) ?? null : null);

  function depth(folder: Folder): number {
    return folder.path.split("/").length - 1;
  }

  async function loadFolders() {
    folders = await request<Folder[]>("/api/folders");
  }

  async function loadItems() {
    const url = view.kind === "folder"
      ? `/api/folders/${view.id}/documents`
      : `/api/documents?${view.kind}=true`;
    items = await request<DocumentItem[]>(url);
    newFolders = view.kind === "open"
      ? await request<NewFolderGroup[]>("/api/suggestions/new-folders")
      : [];
  }

  function profile(folder: Folder): string {
    const parts = [
      folder.profile.partners, folder.profile.document_types, folder.profile.tags,
    ].filter((values) => values.length).map((values) => values.map(([name, count]) => `${name} (${count})`).join(", "));
    return parts.join(" · ");
  }

  function accept(item: DocumentItem, suggestion: Suggestion) {
    void act(() => send(`/api/documents/${item.id}/folders/${suggestion.folder_id}`, "PUT"));
  }

  function decline(item: DocumentItem, suggestion: Suggestion) {
    void act(() => send(`/api/documents/${item.id}/folders/${suggestion.folder_id}?keep=true`, "DELETE"));
  }

  function newFolderAction(group: NewFolderGroup, action: "accept" | "dismiss") {
    void act(() => send(`/api/suggestions/new-folders/${action}`, "POST", { path: group.path }));
  }

  async function refresh() {
    error = null;
    try {
      await loadFolders();
      if (view.kind === "folder" && !folders.some((item) => item.id === (view as { id: string }).id)) {
        view = { kind: "open" };
      }
      await loadItems();
      if (selected) selected = await request<DocumentDetail>(`/api/documents/${selected.id}`);
    } catch (caught) {
      error = message(caught);
    }
  }

  async function show(next: View) {
    view = next;
    selected = null;
    await refresh();
  }

  async function act(action: () => Promise<unknown>) {
    error = null;
    try {
      await action();
    } catch (caught) {
      error = message(caught);
    }
    await refresh();
  }

  async function select(item: DocumentItem) {
    error = null;
    try {
      selected = await request<DocumentDetail>(`/api/documents/${item.id}`);
      rename = selected.filename;
      addTo = "";
    } catch (caught) {
      error = message(caught);
    }
  }

  function createFolder() {
    const parent = current?.id ?? null;
    void act(() => send("/api/folders", "POST", {
      name: newFolder.trim(), parent_id: parent, description: folderDescription.trim() || null,
    }));
    newFolder = "";
    folderDescription = "";
  }

  function renameFolder() {
    if (!current) return;
    const name = prompt("Folder name", current.name);
    if (name && name.trim() !== current.name) {
      void act(() => send(`/api/folders/${current.id}`, "PATCH", { name: name.trim() }));
    }
  }

  function moveFolderToRoot() {
    if (current) void act(() => send(`/api/folders/${current.id}`, "PATCH", { parent_id: null }));
  }

  async function deleteFolder() {
    if (!current || !confirm(`Delete "${current.path}" and its subfolders?`)) return;
    error = null;
    try {
      await send(`/api/folders/${current.id}`, "DELETE");
    } catch (caught) {
      const text = message(caught);
      if (text.startsWith("HTTP 409") && confirm(`${text}\n\nDelete anyway?`)) {
        await act(() => send(`/api/folders/${current!.id}?confirm=true`, "DELETE"));
        return show({ kind: "open" });
      }
      error = text;
      return;
    }
    await show({ kind: "open" });
  }

  function documentAction(path: string, method: string, body?: unknown) {
    if (!selected) return;
    const id = selected.id;
    void act(async () => {
      selected = await send<DocumentDetail>(`/api/documents/${id}${path}`, method, body);
    });
  }

  onMount(() => {
    void refresh();
    // Background processing and folder matching change what is where.
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => window.clearInterval(timer);
  });
</script>

<div class="library">
  <nav>
    <button class={{ active: view.kind === "inbox" }} onclick={() => show({ kind: "inbox" })}>Inbox</button>
    <button class={{ active: view.kind === "open" }} onclick={() => show({ kind: "open" })}>Unfiled</button>
    {#each folders as folder (folder.id)}
      <button
        class={{ active: view.kind === "folder" && view.id === folder.id }}
        style={`padding-left: ${0.6 + depth(folder) * 1}rem`}
        onclick={() => show({ kind: "folder", id: folder.id })}
        title={folder.description ?? folder.path}
      >{folder.name} <small>{folder.document_count}</small></button>
    {/each}
    <button class={{ active: view.kind === "trash" }} onclick={() => show({ kind: "trash" })}>Trash</button>
    <form onsubmit={(event) => { event.preventDefault(); createFolder(); }}>
      <input placeholder={current ? `New folder in ${current.name}` : "New folder"} bind:value={newFolder} />
      <input placeholder="Description (optional)" bind:value={folderDescription} />
      <button type="submit" disabled={!newFolder.trim()}>Create</button>
    </form>
  </nav>

  <section class="list">
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    {#if current}
      <header>
        <h3>{current.path}</h3>
        {#if current.description}<p>{current.description}</p>{/if}
        {#if profile(current)}<p class="profile">Typical: {profile(current)}</p>{/if}
        <button onclick={renameFolder}>Rename</button>
        {#if current.parent_id}<button onclick={moveFolderToRoot}>Move to top level</button>{/if}
        <button onclick={deleteFolder}>Delete</button>
      </header>
    {:else}
      <h3>{view.kind === "inbox" ? "Inbox (being named and filed)" : view.kind === "trash" ? "Trash" : "Unfiled: documents without a folder and document images in the media library"}</h3>
    {/if}
    {#if newFolders.length}
      <div class="new-folders">
        <h4>Suggested new folders</h4>
        {#each newFolders as group (group.path)}
          <div class="new-folder">
            <strong>{group.path}</strong>
            <button onclick={() => newFolderAction(group, "accept")}>Create and file {group.documents.length}</button>
            <button onclick={() => newFolderAction(group, "dismiss")}>Dismiss</button>
            <ul>{#each group.documents as document (document.id)}<li>{document.name} <small>{document.reason}</small></li>{/each}</ul>
          </div>
        {/each}
      </div>
    {/if}
    {#if items.length === 0}<p>Nothing here.</p>{/if}
    <ul>
      {#each items as item (item.id)}
        <li>
          <button class={["link", { active: selected?.id === item.id }]} onclick={() => select(item)}>{item.name}</button>
          {#if item.membership === "automatic"}
            <span class="badge" title={item.reason ?? ""}>automatic</span>
          {/if}
          {#if item.library === "photos"}<span class="badge">media library</span>{/if}
          <small>{bytes(item.size_bytes)}</small>
          {#if item.suggestions?.length}
            <div class="suggestions">
              {#each item.suggestions.filter((suggestion) => !suggestion.new) as suggestion (suggestion.path)}
                <span class="suggestion" title={suggestion.reason}>
                  {suggestion.path}
                  <button title="Put it there" onclick={() => accept(item, suggestion)}>✓</button>
                  <button title="Not there" onclick={() => decline(item, suggestion)}>✕</button>
                </span>
              {/each}
              {#each item.suggestions.filter((suggestion) => suggestion.new) as suggestion (suggestion.path)}
                <span class="suggestion new" title={suggestion.reason}>new: {suggestion.path}</span>
              {/each}
            </div>
          {/if}
          {#if item.library === "photos"}
            <button class="keep" onclick={() => act(() => send(`/api/documents/${item.id}/keep`, "POST"))}>Keep as photo</button>
          {/if}
        </li>
      {/each}
    </ul>
  </section>

  {#if selected}
    <aside>
      <h3>{selected.filename}</h3>
      {#if selected.content.preview_path?.endsWith(".jpg")}
        <img src={`/api/documents/${selected.id}/preview`} alt={selected.filename} />
      {/if}
      <p>
        {selected.content.format} · {bytes(selected.content.size_bytes)} · revision {selected.revision}
        {#if selected.content.partner_name}<br />Partner: {selected.content.partner_name}{/if}
        {#if selected.deleted_at}<br /><strong>In trash</strong>{/if}
      </p>
      <h4>Folders</h4>
      <ul class="memberships">
        {#each selected.memberships.filter((item) => !item.trashed) as membership (membership.folder_id)}
          <li class={membership.kind}>
            {membership.path} · {membership.kind}
            {#if membership.filename !== selected.filename}· as „{membership.filename}“{/if}
            {#if membership.reason}<br /><small>{membership.reason}</small>{/if}
            {#if membership.kind !== "rejected"}
              <button onclick={() => documentAction(`/folders/${membership.folder_id}`, "DELETE")}>Remove</button>
              <button onclick={() => documentAction(`/folders/${membership.folder_id}?keep=true`, "DELETE")}>Remove, keep in root</button>
            {:else}
              <button onclick={() => documentAction(`/folders/${membership.folder_id}`, "PUT")}>Put back</button>
            {/if}
          </li>
        {/each}
      </ul>
      {#if !selected.deleted_at}
        <form onsubmit={(event) => { event.preventDefault(); documentAction(`/folders/${addTo}`, "PUT"); }}>
          <select bind:value={addTo}>
            <option value="">Add to folder…</option>
            {#each folders as folder (folder.id)}<option value={folder.id}>{folder.path}</option>{/each}
          </select>
          <button type="submit" disabled={!addTo}>Add</button>
        </form>
        <form onsubmit={(event) => { event.preventDefault(); documentAction("", "PATCH", { filename: rename }); }}>
          <input bind:value={rename} />
          <button type="submit" disabled={!rename.trim() || rename === selected.filename}>Rename</button>
        </form>
        <p>
          <a href={`/api/documents/${selected.id}/download`}>Download</a>
          · <button onclick={() => documentAction("", "DELETE")}>Move to trash</button>
        </p>
      {:else}
        <button onclick={() => documentAction("/restore", "POST")}>Restore</button>
      {/if}
    </aside>
  {/if}
</div>

<style>
  .library { display: grid; grid-template-columns: 16rem 1fr auto; gap: 1rem; align-items: start; }
  nav { display: grid; gap: .2rem; }
  nav button { text-align: left; background: none; border: none; padding: .3rem .6rem; border-radius: .3rem; cursor: pointer; }
  nav button.active, .link.active { background: #e4e9ee; }
  nav form { display: grid; gap: .3rem; margin-top: 1rem; }
  .list ul { list-style: none; padding: 0; }
  .list li { padding: .3rem 0; border-bottom: 1px solid #eceff1; }
  .link { background: none; border: none; cursor: pointer; padding: .1rem .3rem; text-align: left; }
  .suggestions { margin: .3rem 0 0 .3rem; display: flex; flex-wrap: wrap; gap: .3rem; }
  .suggestion { background: #f3f6e9; border: 1px solid #d5dfb8; border-radius: .3rem; padding: 0 .3rem; font-size: .85rem; }
  .suggestion.new { background: #fdf6e3; border-color: #ecd9a4; }
  .suggestion button, .keep { font-size: .8rem; padding: 0 .3rem; }
  .new-folders { background: #fdf6e3; border: 1px solid #ecd9a4; border-radius: .4rem; padding: .5rem .75rem; margin-bottom: .75rem; }
  .new-folder ul { margin: .2rem 0 .5rem; }
  .profile { color: #69737d; font-size: .85rem; width: 100%; }
  .badge { background: #e8f0fe; color: #1a4b8c; border-radius: .3rem; padding: 0 .4rem; font-size: .8rem; }
  aside { width: 22rem; background: white; border: 1px solid #dfe3e6; border-radius: .4rem; padding: .75rem 1rem; }
  aside img { max-width: 100%; max-height: 18rem; display: block; }
  .memberships { padding-left: 1rem; }
  .memberships li { margin-bottom: .4rem; }
  .memberships .rejected { color: #8a9199; }
  header { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; }
  header h3 { margin-right: auto; }
  .error { color: #a12525; }
  small { color: #69737d; }
</style>
