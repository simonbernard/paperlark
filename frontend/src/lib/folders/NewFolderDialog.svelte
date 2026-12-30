<script lang="ts">
  import { tick } from "svelte";
  import { m } from "../../paraglide/messages";
  import { failedWithCode, message, type Folder } from "../api";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Dialog from "../ui/Dialog.svelte";
  import Form from "../ui/Form.svelte";
  import FormActions from "../ui/FormActions.svelte";
  import SearchSelect from "../ui/SearchSelect.svelte";
  import TextArea from "../ui/TextArea.svelte";
  import TextField from "../ui/TextField.svelte";
  import { TOP, folderNameError, folders as documentFolders, type Folders } from "./folders.svelte";

  type Props = {
    open: boolean;
    /** The library's folders; documents unless given. */
    folders?: Folders;
    /** Where the folder goes unless the user picks another place; null is the top level. */
    parentId: string | null;
    onCreated: (folder: Folder) => void;
  };

  let { open = $bindable(), folders = documentFolders, parentId, onCreated }: Props = $props();
  const photos = $derived(folders.library === "photos");

  let name = $state("");
  let inside = $state(TOP);
  let description = $state("");
  let nameError = $state<string | undefined>();
  let error = $state("");
  let saving = $state(false);
  let form = $state<HTMLFormElement>();

  const places = $derived(folders.places());

  // Every opening starts fresh, inside the folder the user came from.
  $effect(() => {
    if (!open) return;
    name = "";
    description = "";
    inside = parentId ?? TOP;
    nameError = undefined;
    error = "";
    void tick().then(() => form?.querySelector("input")?.focus());
  });

  async function create() {
    error = "";
    nameError = folderNameError(name);
    if (nameError) return;
    saving = true;
    try {
      const folder = await folders.create(name.trim(), inside === TOP ? null : inside, description.trim());
      open = false;
      onCreated(folder);
    } catch (caught) {
      // A name taken by another folder in the same place.
      if (failedWithCode(caught, "folder_name_taken")) nameError = message(caught);
      else error = message(caught);
    } finally {
      saving = false;
    }
  }
</script>

<Dialog
  bind:open
  title={m.folders_new_title()}
  description={photos
    ? m.folders_new_description_photos()
    : m.folders_new_description_documents()}
>
  <Form bind:ref={form} onsubmit={create}>
    {#if error}<Alert>{error}</Alert>{/if}
    <TextField label={m.common_name()} bind:value={name} required maxlength={255} placeholder={photos ? m.folders_new_name_placeholder_photos() : m.folders_new_name_placeholder_documents()} error={nameError} oninput={() => (nameError = undefined)} />
    <SearchSelect label={m.folders_inside()} bind:value={inside} options={places} />
    {#if !photos}
      <TextArea
        label={m.folders_new_what_belongs()}
        bind:value={description}
        maxlength={1000}
        rows={3}
        placeholder={m.folders_description_placeholder()}
        hint={m.folders_new_description_hint()}
      />
    {/if}
    <FormActions>
      <Button variant="secondary" onclick={() => (open = false)}>{m.common_cancel()}</Button>
      <Button type="submit" disabled={saving}>{saving ? m.folders_new_creating() : m.folders_new_create()}</Button>
    </FormActions>
  </Form>
</Dialog>
