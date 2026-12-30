<script lang="ts">
  import Check from "@lucide/svelte/icons/check";
  import Download from "@lucide/svelte/icons/download";
  import FileText from "@lucide/svelte/icons/file-text";
  import FolderInput from "@lucide/svelte/icons/folder-input";
  import FolderMinus from "@lucide/svelte/icons/folder-minus";
  import FolderPlus from "@lucide/svelte/icons/folder-plus";
  import ImageIcon from "@lucide/svelte/icons/image";
  import RotateCcw from "@lucide/svelte/icons/rotate-ccw";
  import Trash from "@lucide/svelte/icons/trash-2";
  import X from "@lucide/svelte/icons/x";
  import { m } from "../../paraglide/messages";
  import { message, previewKind, request, send, type DocumentDetail, type Fact, type PageText, type Suggestion } from "../api";
  import { folderStore as storeOf, TOP } from "../folders/folders.svelte";
  import { formatBytes, formatDate } from "../format";
  import { locale } from "../i18n.svelte";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Chip from "../ui/Chip.svelte";
  import Disclosure from "../ui/Disclosure.svelte";
  import IconButton from "../ui/IconButton.svelte";
  import Note from "../ui/Note.svelte";
  import Pane from "../ui/Pane.svelte";
  import Picker from "../ui/Picker.svelte";
  import Section from "../ui/Section.svelte";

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

  const folders = $derived(
    detail?.memberships.filter((item) => !item.trashed && item.kind !== "rejected") ?? [],
  );
  const preview = $derived(previewKind(detail?.content.preview_path ?? null));
  // A photo lives in exactly one folder of the media library; it moves rather than being filed.
  const photo = $derived(detail?.library === "photos");
  const folderStore = $derived(storeOf(detail?.library ?? "documents"));
  const here = $derived(photo ? undefined : folders.find((item) => item.folder_id === folderId));
  // Folders the document could still be filed in, or a photo moved to: every folder except its current ones.
  const addable = $derived(
    folderStore.places().filter((place) => place.value !== TOP && !folders.some((item) => item.folder_id === place.value)),
  );
  const fileLine = $derived(
    detail
      ? [
        detail.taken_on && m.documents_pane_taken({ date: formatDate(detail.taken_on, "long") }),
        detail.content.format.toUpperCase(),
        formatBytes(detail.content.size_bytes),
        m.documents_pane_added({ date: formatDate(detail.created_at, "long") }),
        detail.revision > 1 && m.documents_pane_version({ version: detail.revision }),
      ].filter(Boolean).join(" · ")
      : "",
  );

  async function load(documentId: string) {
    error = "";
    text = null;
    try {
      const loaded = await request<DocumentDetail>(`/api/documents/${documentId}`);
      if (documentId !== id) return;
      detail = loaded;
      if (previewKind(loaded.content.preview_path) === "text") {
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

  /** Runs a change to the document; the lists showing it, and the folder counts, follow. */
  async function change(run: () => Promise<DocumentDetail>, foldersChanged: boolean) {
    busy = true;
    error = "";
    try {
      detail = await run();
      onChanged();
      if (foldersChanged) void folderStore.load();
    } catch (caught) {
      error = message(caught);
    } finally {
      busy = false;
    }
  }

  function act(path: string, method: string, body?: unknown) {
    return change(() => send<DocumentDetail>(`/api/documents/${id}${path}`, method, body), path.startsWith("/folders"));
  }

  function decide(suggestion: Suggestion, accept: boolean) {
    return change(async () => {
      if (suggestion.new) {
        await send("/api/suggestions/new-folders/accept", "POST", { path: suggestion.path });
        return request<DocumentDetail>(`/api/documents/${id}`);
      }
      const url = `/api/documents/${id}/folders/${suggestion.folder_id}`;
      return send<DocumentDetail>(accept ? url : `${url}?keep=true`, accept ? "PUT" : "DELETE");
    }, true);
  }

  // Takes it out of the folder on screen and tells Paperlark not to file it there again; without
  // any folder left, it goes back to the top level instead of the trash. It then has left the
  // list on screen, so the pane closes.
  async function notHere() {
    if (!here) return;
    await act(`/folders/${here.folder_id}?keep=true`, "DELETE");
    if (!error) onClose();
  }

  // The labels follow the interface's language; the values are in the library's.
  function factLabel(fact: Fact): string {
    return fact.labels[locale()];
  }

  function factValue(fact: Fact): string {
    if (fact.value_type === "date" && /^\d{4}-\d{2}-\d{2}$/.test(fact.value)) return formatDate(fact.value, "long");
    return fact.value;
  }

  function where(path: string | null): string {
    return [folderStore.rootName, ...(path ?? "").split("/").filter(Boolean)].join(" / ");
  }
</script>

<Pane
  title={detail?.filename ?? m.common_loading()}
  label={photo ? m.documents_pane_photo_details() : m.documents_pane_document_details()}
  {onClose}
  onRename={detail && !detail.deleted_at ? (filename) => act("", "PATCH", { filename }) : undefined}
  renameLabel={photo ? m.documents_pane_photo_name() : m.documents_pane_document_name()}
  renameDisabled={busy}
>
  {#if error}<Alert>{error}</Alert>{/if}

  {#if detail}
    {#if detail.suggestions.length}
      <!-- Unfiled documents lead with the decision Paperlark needs from the user. -->
      <Section heading={m.documents_pane_where_heading()} tone="callout">
        <ul class="suggestions">
          {#each detail.suggestions as suggestion (suggestion.path)}
            <li class="suggestion">
              <div class="entry">
                <span class="place">{suggestion.new ? m.documents_pane_new_folder({ path: where(suggestion.path) }) : where(suggestion.path)}</span>
                <Note size="caption">{suggestion.reason}</Note>
              </div>
              <div class="decide">
                {#if suggestion.new}
                  <IconButton
                    label={m.documents_pane_create_and_file_label({ path: suggestion.path })} tooltip={m.documents_pane_create_and_file()}
                    size="md" variant="ghost" accent disabled={busy} onclick={() => decide(suggestion, true)}
                  >
                    <FolderPlus size={16} aria-hidden="true" />
                  </IconButton>
                {:else}
                  <IconButton label={m.documents_pane_file_in({ path: suggestion.path })} tooltip={m.documents_pane_file_here()} size="md" variant="ghost" accent disabled={busy} onclick={() => decide(suggestion, true)}>
                    <Check size={16} aria-hidden="true" />
                  </IconButton>
                  <IconButton label={m.documents_pane_not_in({ path: suggestion.path })} tooltip={m.documents_pane_not_here()} size="md" variant="ghost" disabled={busy} onclick={() => decide(suggestion, false)}>
                    <X size={16} aria-hidden="true" />
                  </IconButton>
                {/if}
              </div>
            </li>
          {/each}
        </ul>
      </Section>
    {/if}

    <!-- An image shows at its own proportions, rounded; text and the placeholder get a quiet background. -->
    <div class="preview">
      {#if preview === "image" && onView}
        <button class="enlarge" aria-label={m.documents_pane_full_screen_label({ name: detail.filename })} title={m.documents_pane_full_screen()} onclick={onView}>
          <img src={`/api/documents/${detail.id}/preview`} alt="" />
        </button>
      {:else if preview === "image"}
        <img src={`/api/documents/${detail.id}/preview`} alt={m.documents_pane_preview_of({ name: detail.filename })} />
      {:else if text !== null}
        <pre class="text">{text}</pre>
      {:else}
        <div class="no-preview">
          {#if photo}<ImageIcon size={40} aria-hidden="true" />{:else}<FileText size={40} aria-hidden="true" />{/if}
          <span>{photo ? m.documents_pane_no_preview_yet() : m.documents_pane_no_preview()}</span>
        </div>
      {/if}
    </div>

    <!-- Every action on the document in one row; folder actions open a list of folders. -->
    <div class="actions">
      <Button variant="secondary" icon={Download} href={`/api/documents/${detail.id}/download`}>{m.common_download()}</Button>
      {#if !detail.deleted_at}
        {#if addable.length}
          <Picker
            label={m.documents_folders()}
            text={photo ? m.documents_pane_move_to_folder() : m.documents_pane_add_to_folder()}
            icon={photo ? FolderInput : FolderPlus}
            placeholder={m.documents_pane_search_folders()}
            disabled={busy}
            options={addable}
            onPick={(folderId) => void act(`/folders/${folderId}`, "PUT")}
          />
        {/if}
        {#if here}
          <Button variant="secondary" icon={FolderMinus} disabled={busy} onclick={notHere}>
            {m.documents_pane_not_belong({ name: folderStore.byId(here.folder_id)?.name ?? "" })}
          </Button>
        {/if}
        <Button variant="secondary" icon={Trash} disabled={busy} onclick={() => act("", "DELETE")}>{m.documents_pane_move_to_trash()}</Button>
      {:else}
        <Button variant="secondary" icon={RotateCcw} disabled={busy} onclick={() => act("/restore", "POST")}>{m.common_restore()}</Button>
      {/if}
    </div>

    {#if !detail.analyzed}
      <Note>{photo ? m.documents_pane_analyzing_photo() : m.documents_pane_analyzing_document()}</Note>
    {/if}

    {#if detail.facts.length}
      <Section heading={m.documents_pane_details()}>
        <dl class="facts">
          {#each detail.facts as fact (fact.key)}
            <dt>{factLabel(fact)}</dt>
            <dd>{factValue(fact)}</dd>
          {/each}
        </dl>
      </Section>
    {/if}

    {#if detail.tags.length}
      <Section heading={m.documents_pane_tags()}>
        <ul class="chips">{#each detail.tags as tag (tag)}<li><Chip>{tag}</Chip></li>{/each}</ul>
      </Section>
    {/if}

    <Section heading={m.documents_pane_location()}>
      {#if detail.deleted_at}
        <p class="place">{m.documents_pane_in_trash_since({ date: formatDate(detail.deleted_at, "long") })}</p>
      {:else if detail.inbox}
        <p class="place">{m.documents_pane_in_inbox()}</p>
      {:else if !folders.length}
        <p class="place">{m.documents_pane_in_no_folder({ root: folderStore.rootName })}</p>
      {:else if photo}
        <p class="place">{where(folders[0].path)}</p>
      {:else}
        <ul class="places">
          {#each folders as item (item.folder_id)}
            <li class="entry">
              <span class="place">{where(item.path)}</span>
              <Note size="caption">
                {item.kind === "manual" ? m.documents_pane_filed_by_you() : item.reason ? m.documents_pane_filed_by_paperlark_because({ reason: item.reason }) : m.documents_filed_by_paperlark()}
                {#if item.filename !== detail.filename} · {m.documents_pane_named_here({ name: item.filename })}{/if}
              </Note>
            </li>
          {/each}
        </ul>
      {/if}
    </Section>

    <Disclosure title={photo ? m.common_description() : m.documents_pane_text()} bind:open={textOpen}>
      {#if pagesError}
        <Alert>{pagesError}</Alert>
      {:else if pages === null}
        <Note>{m.common_loading()}</Note>
      {:else if !pages.length}
        <Note>{photo ? m.documents_pane_not_described_photo() : m.documents_pane_not_read_document()}</Note>
      {:else}
        <div class="pages">
          {#each pages as page (page.page)}
            <section class="page" aria-label={m.documents_pane_page({ page: page.page })}>
              {#if pages.length > 1}<h4 class="page-number">{m.documents_pane_page({ page: page.page })}</h4>{/if}
              {#if page.text.trim()}<p class="page-text">{page.text}</p>{/if}
              {#if page.description}<p class="page-description">{page.description}</p>{/if}
            </section>
          {/each}
        </div>
      {/if}
    </Disclosure>

    <Section heading={m.documents_pane_file()}>
      <Note>{fileLine}</Note>
    </Section>
  {/if}
</Pane>

<style>
  .preview { display: grid; place-items: center; }
  .preview img { max-width: 100%; max-height: 60vh; display: block; border-radius: var(--radius-sm); }
  .enlarge { display: block; padding: 0; border: none; border-radius: var(--radius-sm); background: none; cursor: zoom-in; }
  .text, .no-preview, .pages { width: 100%; border-radius: var(--radius-sm); background: var(--color-background); }
  .text {
    max-height: 18rem;
    overflow: auto;
    margin: 0;
    padding: 1rem;
    font-size: var(--type-caption);
    line-height: 1.5;
    white-space: pre-wrap;
  }
  .no-preview { display: grid; justify-items: center; gap: .5rem; padding: 2.5rem; color: var(--color-muted); font-size: var(--type-small); }
  .actions { display: flex; flex-wrap: wrap; gap: .5rem; }
  .facts { display: grid; grid-template-columns: auto 1fr; gap: .45rem 1rem; margin: 0; font-size: var(--type-small); }
  .facts dt { color: var(--color-muted); }
  .facts dd { margin: 0; overflow-wrap: anywhere; }
  .chips { display: flex; flex-wrap: wrap; gap: .4rem; }
  .places { display: grid; gap: .6rem; }
  .entry { min-width: 0; flex: 1; display: grid; gap: .15rem; }
  .place { margin: 0; font-size: var(--type-small); }
  .suggestions { display: grid; gap: .5rem; }
  .suggestion {
    display: flex;
    align-items: flex-start;
    gap: .75rem;
    padding: .7rem .8rem;
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
  }
  .decide { display: flex; gap: .15rem; }
  .pages { display: grid; gap: 1rem; max-height: 50vh; overflow-y: auto; padding: 1rem; }
  .page { display: grid; gap: .4rem; }
  .page-number { margin: 0; color: var(--color-muted); font-size: var(--type-caption); font-weight: var(--weight-bold); }
  .page-text { margin: 0; font-size: var(--type-small); line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
  .page-description { margin: 0; color: var(--color-muted); font-size: var(--type-small); font-style: italic; line-height: 1.5; }
</style>
