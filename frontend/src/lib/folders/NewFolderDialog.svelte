<script lang="ts">
  import { tick } from "svelte";
  import type { Folder } from "../api";
  import { message } from "../api";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import FormActions from "../ui/FormActions.svelte";
  import Dialog from "../ui/Dialog.svelte";
  import SearchSelect from "../ui/SearchSelect.svelte";
  import TextArea from "../ui/TextArea.svelte";
  import TextField from "../ui/TextField.svelte";
  import { TOP, folders as documentFolders, type Folders } from "./folders.svelte";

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

  async function create(event: SubmitEvent) {
    event.preventDefault();
    error = "";
    const trimmed = name.trim();
    nameError = !trimmed ? "Enter a name for the folder."
      : trimmed.includes("/") ? "A folder name can't contain “/”."
      : undefined;
    if (nameError) {
      form?.querySelector("input")?.focus();
      return;
    }
    saving = true;
    try {
      const folder = await folders.create(trimmed, inside === TOP ? null : inside, description.trim());
      open = false;
      onCreated(folder);
    } catch (caught) {
      const text = message(caught);
      if (text.startsWith("HTTP 409")) nameError = "A folder with this name already exists here.";
      else error = text.replace(/^HTTP \d+: /, "");
    } finally {
      saving = false;
    }
  }
</script>

<Dialog
  bind:open
  title="New folder"
  description={photos
    ? "Photos go where you put them; those without a folder go to the folder of the month they were taken."
    : "Paperlark fills folders by itself: it adds documents that match the folder's name and description."}
>
  <form bind:this={form} class="form" onsubmit={create} novalidate>
    {#if error}<Alert>{error}</Alert>{/if}
    <TextField label="Name" bind:value={name} required maxlength={255} placeholder={photos ? "e.g. Holidays" : "e.g. Car"} error={nameError} oninput={() => (nameError = undefined)} />
    <SearchSelect label="Inside" bind:value={inside} options={places} />
    {#if !photos}
    <TextArea
      label="What belongs here? (optional)"
      bind:value={description}
      maxlength={1000}
      rows={3}
      placeholder="e.g. Insurance, repairs and taxes for our Golf"
      hint="The more specific, the better Paperlark can tell what belongs here. You can change it later."
    />
    {/if}
    <FormActions>
      <Button variant="secondary" onclick={() => (open = false)}>Cancel</Button>
      <Button type="submit" disabled={saving}>{saving ? "Creating…" : "Create folder"}</Button>
    </FormActions>
  </form>
</Dialog>

<style>
  .form { display: grid; gap: 1.25rem; margin-top: 1.5rem; }
</style>
