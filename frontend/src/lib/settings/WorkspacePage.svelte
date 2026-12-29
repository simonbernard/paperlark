<script lang="ts">
  import { onMount } from "svelte";
  import { message, request, send } from "../api";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import FormActions from "../ui/FormActions.svelte";
  import Select from "../ui/Select.svelte";
  import TextArea from "../ui/TextArea.svelte";
  import TextField from "../ui/TextField.svelte";
  import SettingsLayout from "./SettingsLayout.svelte";
  import SettingsSection from "./SettingsSection.svelte";
  import UsersSection from "./UsersSection.svelte";

  type Filing = {
    name: string;
    settings: { language: string; profile: string; updated_at: string | null };
    languages: string[];
    /** The language is fixed once the library holds a document. */
    language_locked: boolean;
  };

  const LANGUAGE_NAMES: Record<string, string> = { de: "Deutsch", en: "English" };

  let languages = $state<string[]>([]);
  let language = $state("");
  let languageLocked = $state(false);
  let name = $state("");
  let profile = $state("");
  let saved = $state({ name: "", language: "", profile: "" });
  let saving = $state(false);
  let filingError = $state("");
  let filingNote = $state("");
  const dirty = $derived(name !== saved.name || language !== saved.language || profile !== saved.profile);

  function applyFiling(filing: Filing) {
    languages = filing.languages;
    language = filing.settings.language;
    languageLocked = filing.language_locked;
    name = filing.name;
    profile = filing.settings.profile;
    saved = { name, language, profile };
  }

  onMount(() => {
    request<Filing>("/api/settings").then(applyFiling).catch((caught) => (filingError = message(caught)));
  });

  async function save(event: SubmitEvent) {
    event.preventDefault();
    saving = true;
    filingError = "";
    filingNote = "";
    try {
      applyFiling(await send<Filing>("/api/settings", "PUT", { name, language, profile }));
      filingNote = "Saved. New documents use these settings.";
    } catch (caught) {
      filingError = message(caught);
    } finally {
      saving = false;
    }
  }
</script>

<SettingsLayout title="Workspace">
  <SettingsSection heading="Filing">
    {#if filingError}<Alert>{filingError}</Alert>{/if}
    {#if languages.length}
      <form class="form" onsubmit={save}>
        <TextField label="Household, team, or organization" bind:value={name} required maxlength={255} />
        <Select
          label="Language of descriptions, tags, facts, and file names"
          bind:value={language}
          options={languages.map((code) => ({ value: code, label: LANGUAGE_NAMES[code] ?? code }))}
          disabled={languageLocked}
          hint={languageLocked
            ? "Fixed once the library holds documents, so everything Paperlark writes stays in one language."
            : "Choose before the first upload: it is fixed once the library holds documents."}
        />
        <TextArea
          label="About us"
          hint="Whose archive this is, e.g. names, address, employer. It helps Paperlark tell your documents' sender from the recipient."
          rows={4}
          maxlength={4000}
          bind:value={profile}
        />
        <FormActions status={filingNote && !dirty ? filingNote : ""}>
          <Button type="submit" disabled={saving || !dirty || !name.trim()}>{saving ? "Saving…" : "Save"}</Button>
        </FormActions>
      </form>
    {/if}
  </SettingsSection>

  <SettingsSection heading="Users">
    <UsersSection />
  </SettingsSection>
</SettingsLayout>

<style>
  .form { display: grid; gap: 1.25rem; }
</style>
