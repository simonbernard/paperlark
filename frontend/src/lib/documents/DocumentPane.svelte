<script lang="ts">
  import Check from "@lucide/svelte/icons/check";
  import FolderPlus from "@lucide/svelte/icons/folder-plus";
  import Download from "@lucide/svelte/icons/download";
  import ChevronDown from "@lucide/svelte/icons/chevron-down";
  import FolderMinus from "@lucide/svelte/icons/folder-minus";
  import FolderInput from "@lucide/svelte/icons/folder-input";
  import Pencil from "@lucide/svelte/icons/pencil";
  import { tick } from "svelte";
  import FileText from "@lucide/svelte/icons/file-text";
  import ImageIcon from "@lucide/svelte/icons/image";
  import RotateCcw from "@lucide/svelte/icons/rotate-ccw";
  import Trash from "@lucide/svelte/icons/trash-2";
  import X from "@lucide/svelte/icons/x";
  import { bytes, message, request, send, type DocumentDetail, type Fact, type PageText, type Suggestion } from "../api";
  import { folderStore as storeOf } from "../folders/folders.svelte";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Disclosure from "../ui/Disclosure.svelte";
  import Pane from "../ui/Pane.svelte";
  import Picker from "../ui/Picker.svelte";
  import { TOP } from "../folders/folders.svelte";

  type Props = {
    id: string;
    /** The folder the list shows, if any; the pane offers to take the document out of it. */
    folderId?: string;
    onClose: () => void;
    /** The document moved or changed, so lists showing it are out of date. */
    onChanged: () => void;
    /** Opens the image full screen; the preview becomes a button for it. */
    onView?: () => void;
  };

  let { id, folderId, onClose, onChanged, onView }: Props = $props();

  let detail = $state<DocumentDetail | null>(null);
  let text = $state<string | null>(null);
  let error = $state("");
  let busy = $state(false);
  let textOpen = $state(false);
  let pages = $state<PageText[] | null>(null);
  let pagesError = $state("");
  let renaming = $state(false);
  let newName = $state("");
  let nameInput = $state<HTMLInputElement>();
  // Focus returns to the Rename button once the name field closes.
  const renameButtonId = $props.id();

  const folders = $derived(
    detail?.memberships.filter((item) => !item.trashed && item.kind !== "rejected") ?? [],
  );
  const preview = $derived(detail?.content.preview_path ?? null);
  // A photo lives in exactly one folder of the media library; it moves rather than being filed.
  const photo = $derived(detail?.library === "photos");
  const folderStore = $derived(storeOf(detail?.library ?? "documents"));
  const here = $derived(photo ? undefined : folders.find((item) => item.folder_id === folderId));
  // Folders the document could still be filed in, or a photo moved to: every folder except its current ones.
  const addable = $derived(
    folderStore.places().filter((place) => place.value !== TOP && !folders.some((item) => item.folder_id === place.value)),
  );

  async function load(documentId: string) {
    error = "";
    text = null;
    try {
      const loaded = await request<DocumentDetail>(`/api/documents/${documentId}`);
      if (documentId !== id) return;
      detail = loaded;
      if (loaded.content.preview_path?.endsWith(".txt")) {
        const response = await fetch(`/api/documents/${documentId}/preview`);
        if (response.ok && documentId === id) text = await response.text();
      }
    } catch (caught) {
      if (documentId === id) error = message(caught);
    }
  }

  // Every document starts with its text collapsed.
  $effect(() => {
    detail = null;
    textOpen = false;
    renaming = false;
    pages = null;
    pagesError = "";
    void load(id);
  });

  // The full text can be long, so it loads only once someone opens it.
  $effect(() => {
    if (!textOpen || pages !== null) return;
    const documentId = id;
    request<PageText[]>(`/api/documents/${documentId}/text`)
      .then((loaded) => { if (documentId === id) pages = loaded; })
      .catch((caught) => { if (documentId === id) pagesError = message(caught); });
  });

  async function decide(suggestion: Suggestion, accept: boolean) {
    busy = true;
    error = "";
    try {
      if (suggestion.new) {
        await send("/api/suggestions/new-folders/accept", "POST", { path: suggestion.path });
        detail = await request<DocumentDetail>(`/api/documents/${id}`);
      } else {
        const url = `/api/documents/${id}/folders/${suggestion.folder_id}`;
        detail = await send<DocumentDetail>(accept ? url : `${url}?keep=true`, accept ? "PUT" : "DELETE");
      }
      onChanged();
      void folderStore.load();
    } catch (caught) {
      error = message(caught).replace(/^HTTP \d+: /, "");
    } finally {
      busy = false;
    }
  }

  async function act(path: string, method: string, body?: unknown) {
    busy = true;
    error = "";
    try {
      detail = await send<DocumentDetail>(`/api/documents/${id}${path}`, method, body);
      onChanged();
      if (path.startsWith("/folders")) void folderStore.load();
    } catch (caught) {
      error = message(caught).replace(/^HTTP \d+: /, "");
    } finally {
      busy = false;
    }
  }

  async function startRename() {
    if (!detail) return;
    newName = detail.filename;
    renaming = true;
    await tick();
    nameInput?.focus();
    // Select the name without its extension, as file managers do.
    const dot = newName.lastIndexOf(".");
    nameInput?.setSelectionRange(0, dot > 0 ? dot : newName.length);
  }

  async function stopRename(save: boolean) {
    // Enter and Esc close the field, which fires blur as well; only the first call counts.
    if (!renaming) return;
    const name = newName.trim();
    renaming = false;
    if (save && detail && name && name !== detail.filename) await act("", "PATCH", { filename: name });
    await tick();
    document.getElementById(renameButtonId)?.focus();
  }

  function renameKeys(event: KeyboardEvent) {
    if (event.key === "Enter") { event.preventDefault(); void stopRename(true); }
    if (event.key === "Escape") { event.preventDefault(); void stopRename(false); }
  }

  // Takes it out of the folder on screen and tells Paperlark not to file it there again; without
  // any folder left, it goes back to the top level instead of the trash. It then has left the
  // list on screen, so the pane closes.
  async function notHere() {
    if (!here) return;
    await act(`/folders/${here.folder_id}?keep=true`, "DELETE");
    if (!error) onClose();
  }

  function day(value: string): string {
    return new Date(value).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
  }

  function shown(fact: Fact): string {
    if (fact.value_type === "date" && /^\d{4}-\d{2}-\d{2}$/.test(fact.value)) return day(fact.value);
    return fact.value;
  }

  function where(path: string | null): string {
    return [folderStore.rootName, ...(path ?? "").split("/").filter(Boolean)].join(" / ");
  }
</script>

{#snippet renameButton()}
  {#if detail && !detail.deleted_at}
    <button id={renameButtonId} class="icon" aria-label="Rename" title="Rename" disabled={busy} onclick={startRename}>
      <Pencil size={16} aria-hidden="true" />
    </button>
  {/if}
{/snippet}

{#snippet renameField()}
  <input
    bind:this={nameInput}
    bind:value={newName}
    class="rename"
    aria-label={photo ? "Photo name" : "Document name"}
    maxlength={255}
    onkeydown={renameKeys}
    onblur={() => stopRename(true)}
  />
{/snippet}

<Pane
  title={detail?.filename ?? "Loading…"}
  label={photo ? "Photo details" : "Document details"}
  {onClose}
  heading={renaming ? renameField : undefined}
  actions={renameButton}
>

  {#if error}<Alert>{error}</Alert>{/if}

  {#if detail}
    {#if detail.suggestions.length}
      <!-- Unfiled documents lead with the decision Paperlark needs from the user. -->
      <section class="section decide-block">
        <h3 class="heading">Where does this belong?</h3>
        <ul class="suggestions">
          {#each detail.suggestions as suggestion (suggestion.path)}
            <li class="suggestion">
              <div class="suggestion-text">
                <span class="place">{suggestion.new ? `New folder: ${where(suggestion.path)}` : where(suggestion.path)}</span>
                <span class="why">{suggestion.reason}</span>
              </div>
              <div class="decide">
                {#if suggestion.new}
                  <button class="icon accept" disabled={busy} aria-label={`Create ${suggestion.path} and file the documents suggested for it`} title="Create folder and file" onclick={() => decide(suggestion, true)}>
                    <FolderPlus size={16} aria-hidden="true" />
                  </button>
                {:else}
                  <button class="icon accept" disabled={busy} aria-label={`File in ${suggestion.path}`} title="File here" onclick={() => decide(suggestion, true)}>
                    <Check size={16} aria-hidden="true" />
                  </button>
                  <button class="icon" disabled={busy} aria-label={`Not in ${suggestion.path}`} title="Not here" onclick={() => decide(suggestion, false)}>
                    <X size={16} aria-hidden="true" />
                  </button>
                {/if}
              </div>
            </li>
          {/each}
        </ul>
      </section>
    {/if}

    <div class="preview">
      {#if preview?.endsWith(".jpg") && onView}
        <button class="enlarge" aria-label={`View ${detail.filename} full screen`} title="Full screen" onclick={onView}>
          <img src={`/api/documents/${detail.id}/preview`} alt="" />
        </button>
      {:else if preview?.endsWith(".jpg")}
        <img src={`/api/documents/${detail.id}/preview`} alt={`Preview of ${detail.filename}`} />
      {:else if photo}
        <div class="no-preview"><ImageIcon size={40} aria-hidden="true" /><span>No preview yet</span></div>
      {:else if text !== null}
        <pre class="text">{text}</pre>
      {:else}
        <div class="no-preview"><FileText size={40} aria-hidden="true" /><span>No preview</span></div>
      {/if}
    </div>

    <!-- Every action on the document in one row; folder actions open a menu of folders. -->
    <div class="actions">
      <Button variant="secondary" href={`/api/documents/${detail.id}/download`}>
        <span class="with-icon"><Download size={16} aria-hidden="true" /> Download</span>
      </Button>
      {#if !detail.deleted_at}
        {#if addable.length}
          <Picker
            label="Folders"
            placeholder="Search folders…"
            disabled={busy}
            options={addable}
            onPick={(folderId) => void act(`/folders/${folderId}`, "PUT")}
          >
            {#snippet trigger()}
              {#if photo}<FolderInput size={16} aria-hidden="true" /> Move to folder{:else}<FolderPlus size={16} aria-hidden="true" /> Add to folder{/if}
              <ChevronDown size={14} aria-hidden="true" />
            {/snippet}
          </Picker>
        {/if}
        {#if here}
          <Button variant="secondary" disabled={busy} onclick={notHere}>
            <span class="with-icon"><FolderMinus size={16} aria-hidden="true" /> Doesn't belong in {folderStore.byId(here.folder_id)?.name}</span>
          </Button>
        {/if}
        <Button variant="secondary" disabled={busy} onclick={() => act("", "DELETE")}>
          <span class="with-icon"><Trash size={16} aria-hidden="true" /> Move to trash</span>
        </Button>
      {:else}
        <Button variant="secondary" disabled={busy} onclick={() => act("/restore", "POST")}>
          <span class="with-icon"><RotateCcw size={16} aria-hidden="true" /> Restore</span>
        </Button>
      {/if}
    </div>

    {#if !detail.analyzed}
      <p class="note">Paperlark is still {photo ? "looking at this photo" : "reading this document"}.</p>
    {/if}


    {#if detail.facts.length}
      <section class="section">
        <h3 class="heading">Details</h3>
        <dl class="facts">
          {#each detail.facts as fact (fact.key)}
            <dt>{fact.labels.en}</dt>
            <dd>{shown(fact)}</dd>
          {/each}
        </dl>
      </section>
    {/if}

    {#if detail.tags.length}
      <section class="section">
        <h3 class="heading">Tags</h3>
        <ul class="tags">{#each detail.tags as tag (tag)}<li>{tag}</li>{/each}</ul>
      </section>
    {/if}

    <section class="section">
      <h3 class="heading">Location</h3>
      {#if detail.deleted_at}
        <p class="place">In the trash since {day(detail.deleted_at)}</p>
      {:else if detail.inbox}
        <p class="place">Inbox, being named and filed</p>
      {:else if !folders.length}
        <p class="place">{folderStore.rootName}, in no folder</p>
      {:else if photo}
        <p class="place">{where(folders[0].path)}</p>
      {:else}
        <ul class="places">
          {#each folders as item (item.folder_id)}
            <li class="entry">
              <span class="place">{where(item.path)}</span>
              <span class="why">
                {item.kind === "manual" ? "Filed by you" : `Filed by Paperlark${item.reason ? `: ${item.reason}` : ""}`}
                {#if item.filename !== detail.filename} · named “{item.filename}” here{/if}
              </span>
            </li>
          {/each}
        </ul>
      {/if}
    </section>

    <Disclosure title={photo ? "Description" : "Text"} bind:open={textOpen}>
      {#if pagesError}
        <Alert>{pagesError}</Alert>
      {:else if pages === null}
        <p class="note">Loading…</p>
      {:else if !pages.length}
        <p class="note">Paperlark has not {photo ? "described this photo" : "read this document"} yet.</p>
      {:else}
        <div class="pages">
          {#each pages as page (page.page)}
            <section class="page" aria-label={`Page ${page.page}`}>
              {#if pages.length > 1}<h4 class="page-number">Page {page.page}</h4>{/if}
              {#if page.text.trim()}<p class="page-text">{page.text}</p>{/if}
              {#if page.description}<p class="page-description">{page.description}</p>{/if}
            </section>
          {/each}
        </div>
      {/if}
    </Disclosure>

    <section class="section">
      <h3 class="heading">File</h3>
      <p class="file">
        {#if detail.taken_on}{`Taken ${day(detail.taken_on + "T00:00:00")} · `}{/if}{detail.content.format.toUpperCase()} · {bytes(detail.content.size_bytes)} · added {day(detail.created_at)}{detail.revision > 1 ? ` · version ${detail.revision}` : ""}
      </p>
    </section>
  {/if}
</Pane>

<style>
  .icon {
    width: 2rem;
    height: 2rem;
    display: grid;
    place-items: center;
    flex: none;
    padding: 0;
    border: none;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-muted);
    cursor: pointer;
  }
  .icon:hover:not(:disabled) { background: var(--color-background); color: var(--color-ink); }
  .icon:disabled { opacity: .5; cursor: default; }
  .accept { color: var(--color-accent); }
  .icon:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  /* An image shows at its own proportions, rounded, with nothing filling the space beside it;
     text and the placeholder get a quiet background instead. */
  .preview { display: grid; place-items: center; }
  .preview img { max-width: 100%; max-height: 60vh; display: block; border-radius: var(--radius-sm); }
  .enlarge { display: block; padding: 0; border: none; border-radius: var(--radius-sm); background: none; cursor: zoom-in; }
  .enlarge:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .text, .no-preview { border-radius: var(--radius-sm); background: var(--color-background); }
  .text {
    width: 100%;
    max-height: 18rem;
    overflow: auto;
    margin: 0;
    padding: 1rem;
    font-size: var(--type-caption);
    line-height: 1.5;
    white-space: pre-wrap;
  }
  .no-preview { width: 100%; display: grid; justify-items: center; gap: .5rem; padding: 2.5rem; color: var(--color-muted); font-size: var(--type-small); }
  .actions { display: flex; flex-wrap: wrap; gap: .5rem; }
  /* Plain buttons and menu buttons share one size, so the row reads as one toolbar. */
  .with-icon { display: inline-flex; align-items: center; gap: .45rem; }
  .note { margin: 0; color: var(--color-muted); font-size: var(--type-small); }
  .section { display: grid; gap: .5rem; }
  .heading {
    margin: 0;
    color: var(--color-muted);
    font-size: var(--type-caption);
    font-weight: 700;
    letter-spacing: .14em;
    text-transform: uppercase;
  }
  .facts { display: grid; grid-template-columns: auto 1fr; gap: .45rem 1rem; margin: 0; font-size: var(--type-small); }
  .facts dt { color: var(--color-muted); }
  .facts dd { margin: 0; overflow-wrap: anywhere; }
  .tags { display: flex; flex-wrap: wrap; gap: .4rem; margin: 0; padding: 0; list-style: none; }
  .tags li {
    padding: .2rem .6rem;
    border-radius: 999px;
    background: var(--color-accent-soft);
    color: var(--color-accent-hover);
    font-size: var(--type-caption);
    font-weight: 650;
  }
  .places { display: grid; gap: .6rem; margin: 0; padding: 0; list-style: none; }
  .entry { display: grid; gap: .15rem; }
  .rename {
    width: 100%;
    padding: .35rem .6rem;
    border: none;
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    box-shadow: var(--shadow-focus);
    color: var(--color-ink);
    font-family: var(--font-heading);
    font-size: 1.25rem;
    letter-spacing: -.02em;
    outline: none;
  }
  .place { margin: 0; font-size: var(--type-small); }
  .why { color: var(--color-muted); font-size: var(--type-caption); line-height: 1.4; }
  .file { margin: 0; color: var(--color-muted); font-size: var(--type-small); }
  .suggestions { display: grid; gap: .5rem; margin: 0; padding: 0; list-style: none; }
  .decide-block { padding: 1rem; border-radius: var(--radius-md); background: var(--color-accent-soft); }
  .decide-block .heading { color: var(--color-accent-hover); }
  .suggestion {
    display: flex;
    align-items: flex-start;
    gap: .75rem;
    padding: .7rem .8rem;
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
  }
  .suggestion-text { min-width: 0; flex: 1; display: grid; gap: .15rem; }
  .decide { display: flex; gap: .15rem; }
  .pages { display: grid; gap: 1rem; max-height: 50vh; overflow-y: auto; padding: 1rem; border-radius: var(--radius-sm); background: var(--color-background); }
  .page { display: grid; gap: .4rem; }
  .page-number { margin: 0; color: var(--color-muted); font-size: var(--type-caption); font-weight: 700; }
  .page-text { margin: 0; font-size: var(--type-small); line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
  .page-description { margin: 0; color: var(--color-muted); font-size: var(--type-small); font-style: italic; line-height: 1.5; }
  @media (forced-colors: active) { .icon:focus-visible { outline: 2px solid; } }
</style>
