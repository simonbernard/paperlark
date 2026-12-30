<script lang="ts">
  import Trash from "@lucide/svelte/icons/trash-2";
  import { untrack } from "svelte";
  import { m } from "../../paraglide/messages";
  import { failedWithCode, message } from "../api";
  import { documentTypeName } from "../documentTypes";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Chip from "../ui/Chip.svelte";
  import Dialog from "../ui/Dialog.svelte";
  import Form from "../ui/Form.svelte";
  import FormActions from "../ui/FormActions.svelte";
  import Note from "../ui/Note.svelte";
  import Pane from "../ui/Pane.svelte";
  import SearchSelect from "../ui/SearchSelect.svelte";
  import Section from "../ui/Section.svelte";
  import TextArea from "../ui/TextArea.svelte";
  import TextField from "../ui/TextField.svelte";
  import { TOP, folderNameError, folders as documentFolders, type FolderChanges, type Folders } from "./folders.svelte";

  type Props = {
    id: string;
    /** The library's folders; documents unless given. */
    folders?: Folders;
    onClose: () => void;
    /** The folder is gone; its documents' place, the parent (null for the top level), is next. */
    onDeleted: (parentId: string | null) => void;
  };

  let { id, folders = documentFolders, onClose, onDeleted }: Props = $props();

  const PROFILE = [
    ["partners", m.folders_pane_partners],
    ["document_types", m.folders_pane_document_types],
    ["tags", m.folders_pane_tags],
  ] as const;

  // Photo folders hold what the user put there; they neither fill themselves nor learn.
  const photos = $derived(folders.library === "photos");

  const folder = $derived(folders.byId(id));
  const places = $derived(folders.places(id));
  const subfolders = $derived(folders.subtree(id).length - 1);
  const contents = $derived.by(() => {
    if (!folder) return "";
    const count = folder.document_count;
    const items = photos ? m.folders_pane_photos({ count }) : m.folders_pane_documents({ count });
    return subfolders ? `${items} · ${m.folders_pane_subfolders({ count: subfolders })}` : items;
  });
  const consequence = $derived(
    [
      subfolders ? m.folders_pane_delete_subfolders({ count: subfolders }) : "",
      photos ? m.folders_pane_delete_photos() : m.folders_pane_delete_documents(),
    ].filter(Boolean).join(" "),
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

  async function save() {
    error = "";
    status = "";
    nameError = folderNameError(name);
    if (nameError) return;
    saving = true;
    try {
      await folders.update(id, changes);
      status = photos ? m.common_saved() : m.folders_pane_saved_check();
    } catch (caught) {
      // A name taken by another folder in the same place.
      if (failedWithCode(caught, "folder_name_taken")) nameError = message(caught);
      else error = message(caught);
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
      error = message(caught);
    } finally {
      deleting = false;
    }
  }
</script>

{#if folder}
  <Pane title={folder.name} label={m.folders_pane_label()} {onClose}>
    {#if error}<Alert>{error}</Alert>{/if}

    <Form onsubmit={save}>
      <TextField label={m.common_name()} bind:value={name} required maxlength={255} error={nameError} oninput={() => (nameError = undefined)} />
      <SearchSelect label={m.folders_inside()} bind:value={inside} options={places} />
      {#if !photos}
        <TextArea
          label={m.folders_pane_what_belongs()}
          bind:value={description}
          maxlength={1000}
          rows={4}
          placeholder={m.folders_description_placeholder()}
          hint={m.folders_pane_description_hint()}
        />
      {/if}
      <FormActions {status}>
        <Button type="submit" disabled={!dirty || saving}>{saving ? m.common_saving() : m.folders_pane_save_changes()}</Button>
      </FormActions>
    </Form>

    {#if !photos}
      <Section heading={m.folders_pane_learned()}>
        {#if PROFILE.every(([key]) => !folder.profile[key].length)}
          <Note>{m.folders_pane_learned_empty()}</Note>
        {:else}
          <dl class="profile">
            {#each PROFILE as [key, label] (key)}
              {#if folder.profile[key].length}
                <dt>{label()}</dt>
                <dd>
                  <ul class="chips">
                    {#each folder.profile[key] as [value, times] (value)}<li><Chip count={times}>{key === "document_types" ? documentTypeName(value) : value}</Chip></li>{/each}
                  </ul>
                </dd>
              {/if}
            {/each}
          </dl>
        {/if}
      </Section>
    {/if}

    <Section heading={m.folders_pane_contents()}>
      <Note>{contents}</Note>
    </Section>

    <div>
      <Button variant="secondary" icon={Trash} onclick={() => (confirmOpen = true)}>{m.folders_pane_delete()}</Button>
    </div>
  </Pane>

  <Dialog bind:open={confirmOpen} title={m.folders_pane_delete_title({ name: folder.name })} description={consequence}>
    <FormActions>
      <Button variant="secondary" onclick={() => (confirmOpen = false)}>{m.common_cancel()}</Button>
      <Button variant="danger" disabled={deleting} onclick={remove}>{deleting ? m.folders_pane_deleting() : m.folders_pane_delete()}</Button>
    </FormActions>
  </Dialog>
{/if}

<style>
  .profile { display: grid; gap: .6rem; margin: 0; }
  .profile dt { color: var(--color-muted); font-size: var(--type-small); }
  .profile dd { margin: 0; }
  .chips { display: flex; flex-wrap: wrap; gap: .4rem; }
</style>
