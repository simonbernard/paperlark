<script lang="ts">
  import Trash from "@lucide/svelte/icons/trash-2";
  import { untrack } from "svelte";
  import { message } from "../api";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import FormActions from "../ui/FormActions.svelte";
  import Dialog from "../ui/Dialog.svelte";
  import Pane from "../ui/Pane.svelte";
  import SearchSelect from "../ui/SearchSelect.svelte";
  import TextArea from "../ui/TextArea.svelte";
  import TextField from "../ui/TextField.svelte";
  import { TOP, folders as documentFolders, type FolderChanges, type Folders } from "./folders.svelte";

  type Props = {
    id: string;
    /** The library's folders; documents unless given. */
    folders?: Folders;
    onClose: () => void;
    /** The folder is gone; its documents' place, the parent (null for the top level), is next. */
    onDeleted: (parentId: string | null) => void;
  };

  let { id, folders = documentFolders, onClose, onDeleted }: Props = $props();
  // Photo folders hold what the user put there; they neither fill themselves nor learn.
  const photos = $derived(folders.library === "photos");
  const noun = $derived(photos ? ["photo", "photos"] : ["document", "documents"]);

  const folder = $derived(folders.byId(id));
  const places = $derived(folders.places(id));
  const subfolders = $derived(folders.subtree(id).length - 1);
  const contents = $derived.by(() => {
    if (!folder) return "";
    const documents = `${folder.document_count} ${folder.document_count === 1 ? noun[0] : noun[1]}`;
    return subfolders ? `${documents} · ${subfolders} ${subfolders === 1 ? "subfolder" : "subfolders"}` : documents;
  });
  const consequence = $derived(
    (subfolders === 1 ? "Its subfolder is deleted too. " : subfolders ? `Its ${subfolders} subfolders are deleted too. ` : "")
      + (photos
        ? "Its photos move to the trash, where you can restore them."
        : "Documents that are in no other folder move to the trash, where you can restore them."),
  );

  let name = $state("");
  let inside = $state(TOP);
  let description = $state("");
  let nameError = $state<string | undefined>();
  let error = $state("");
  let status = $state("");
  let saving = $state(false);
  let confirmOpen = $state(false);
  let deleting = $state(false);

  // The form starts from the folder whenever another folder opens, not while editing it.
  $effect(() => {
    const current = untrack(() => folders.byId(id));
    if (!current) return;
    name = current.name;
    inside = current.parent_id ?? TOP;
    description = current.description ?? "";
    nameError = undefined;
    error = "";
    status = "";
  });

  const changes = $derived.by<FolderChanges>(() => {
    if (!folder) return {};
    const result: FolderChanges = {};
    if (name.trim() !== folder.name) result.name = name.trim();
    if (inside !== (folder.parent_id ?? TOP)) result.parent_id = inside === TOP ? null : inside;
    if (description.trim() !== (folder.description ?? "")) result.description = description.trim() || null;
    return result;
  });
  const dirty = $derived(Object.keys(changes).length > 0);

  async function save(event: SubmitEvent) {
    event.preventDefault();
    error = "";
    status = "";
    if (!name.trim()) nameError = "Enter a name for the folder.";
    else if (name.includes("/")) nameError = "A folder name can't contain “/”.";
    if (nameError) return;
    saving = true;
    try {
      await folders.update(id, changes);
      status = photos ? "Saved." : "Saved. Paperlark checks which documents fit now.";
    } catch (caught) {
      const text = message(caught).replace(/^HTTP \d+: /, "");
      if (/name/i.test(text)) nameError = "A folder with this name already exists here.";
      else error = text;
    } finally {
      saving = false;
    }
  }

  async function remove() {
    if (!folder) return;
    deleting = true;
    error = "";
    const parentId = folder.parent_id;
    try {
      await folders.remove(id);
      confirmOpen = false;
      onDeleted(parentId);
    } catch (caught) {
      confirmOpen = false;
      error = message(caught).replace(/^HTTP \d+: /, "");
    } finally {
      deleting = false;
    }
  }

  const PROFILE = [
    ["partners", "Partners"],
    ["document_types", "Document types"],
    ["tags", "Tags"],
  ] as const;
</script>

{#if folder}
  <Pane title={folder.name} label="Folder settings" {onClose}>
    {#if error}<Alert>{error}</Alert>{/if}

    <form class="form" onsubmit={save} novalidate>
      <TextField label="Name" bind:value={name} required maxlength={255} error={nameError} oninput={() => (nameError = undefined)} />
      <SearchSelect label="Inside" bind:value={inside} options={places} />
      {#if !photos}
      <TextArea
        label="What belongs here?"
        bind:value={description}
        maxlength={1000}
        rows={4}
        placeholder="e.g. Insurance, repairs and taxes for our Golf"
        hint="Paperlark files documents that match the folder's name and this description."
      />
      {/if}
      <FormActions {status}>
        <Button type="submit" disabled={!dirty || saving}>{saving ? "Saving…" : "Save changes"}</Button>
      </FormActions>
    </form>

    {#if !photos}
    <section class="section">
      <h3 class="heading">What Paperlark learned</h3>
      {#if PROFILE.every(([key]) => !folder.profile[key].length)}
        <p class="note">Nothing yet. Paperlark learns from the documents you file here yourself.</p>
      {:else}
        <dl class="profile">
          {#each PROFILE as [key, label] (key)}
            {#if folder.profile[key].length}
              <dt>{label}</dt>
              <dd>
                <ul class="chips">
                  {#each folder.profile[key] as [value, count] (value)}<li>{value} <span class="count">{count}</span></li>{/each}
                </ul>
              </dd>
            {/if}
          {/each}
        </dl>
      {/if}
    </section>
    {/if}

    <section class="section">
      <h3 class="heading">Contents</h3>
      <p class="note">{contents}</p>
    </section>

    <section class="section">
      <Button variant="secondary" onclick={() => (confirmOpen = true)}>
        <span class="with-icon"><Trash size={16} aria-hidden="true" /> Delete folder</span>
      </Button>
    </section>
  </Pane>

  <Dialog
    bind:open={confirmOpen}
    title={`Delete “${folder.name}”?`}
    description={consequence}
  >
    <div class="confirm">
      <FormActions>
        <Button variant="secondary" onclick={() => (confirmOpen = false)}>Cancel</Button>
        <Button variant="danger" disabled={deleting} onclick={remove}>{deleting ? "Deleting…" : "Delete folder"}</Button>
      </FormActions>
    </div>
  </Dialog>
{/if}

<style>
  .form { display: grid; gap: 1.1rem; }
  .section { display: grid; gap: .5rem; justify-items: start; }
  .heading {
    margin: 0;
    color: var(--color-muted);
    font-size: var(--type-caption);
    font-weight: 700;
    letter-spacing: .14em;
    text-transform: uppercase;
  }
  .note { margin: 0; color: var(--color-muted); font-size: var(--type-small); line-height: 1.5; }
  .profile { display: grid; gap: .6rem; margin: 0; }
  .profile dt { color: var(--color-muted); font-size: var(--type-small); }
  .profile dd { margin: 0; }
  .chips { display: flex; flex-wrap: wrap; gap: .4rem; margin: 0; padding: 0; list-style: none; }
  .chips li {
    padding: .2rem .6rem;
    border-radius: 999px;
    background: var(--color-accent-soft);
    color: var(--color-accent-hover);
    font-size: var(--type-caption);
    font-weight: 650;
  }
  .count { color: var(--color-muted); font-weight: 400; }
  .with-icon { display: inline-flex; align-items: center; gap: .45rem; }
  .confirm { margin-top: 1.5rem; }
</style>
