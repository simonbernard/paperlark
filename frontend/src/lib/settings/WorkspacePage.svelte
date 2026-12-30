<script lang="ts">
  import { onMount } from "svelte";
  import { m } from "../../paraglide/messages";
  import { message, request, send } from "../api";
  import { languageOptions, setLanguage } from "../i18n.svelte";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Form from "../ui/Form.svelte";
  import FormActions from "../ui/FormActions.svelte";
  import Select from "../ui/Select.svelte";
  import TextArea from "../ui/TextArea.svelte";
  import Section from "../ui/Section.svelte";
  import TextField from "../ui/TextField.svelte";
  import SettingsLayout from "./SettingsLayout.svelte";
  import UsersSection from "./UsersSection.svelte";

  type Filing = {
    name: string;
    settings: { language: string; profile: string; updated_at: string | null };
    languages: string[];
    /** The language is fixed once the library holds a document. */
    language_locked: boolean;
  };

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
    setLanguage(language);
  }

  onMount(() => {
    request<Filing>("/api/settings").then(applyFiling).catch((caught) => (filingError = message(caught)));
  });

  async function save() {
    saving = true;
    filingError = "";
    filingNote = "";
    try {
      applyFiling(await send<Filing>("/api/settings", "PUT", { name, language, profile }));
      filingNote = m.settings_workspace_saved();
    } catch (caught) {
      filingError = message(caught);
    } finally {
      saving = false;
    }
  }
</script>

<SettingsLayout title={m.settings_workspace_title()}>
  <Section heading={m.settings_workspace_filing()} level={2} spacing="loose">
    {#if filingError}<Alert>{filingError}</Alert>{/if}
    {#if languages.length}
      <Form onsubmit={save}>
        <TextField label={m.settings_workspace_name()} bind:value={name} required maxlength={255} />
        <Select
          label={m.settings_workspace_language()}
          bind:value={language}
          options={languageOptions(languages)}
          disabled={languageLocked}
          hint={languageLocked ? m.settings_workspace_language_locked() : m.settings_workspace_language_hint()}
        />
        <TextArea
          label={m.settings_workspace_profile()}
          hint={m.settings_workspace_profile_hint()}
          rows={4}
          maxlength={4000}
          bind:value={profile}
        />
        <FormActions status={filingNote && !dirty ? filingNote : ""}>
          <Button type="submit" disabled={saving || !dirty || !name.trim()}>{saving ? m.common_saving() : m.common_save()}</Button>
        </FormActions>
      </Form>
    {/if}
  </Section>

  <Section heading={m.settings_workspace_users()} level={2} spacing="loose">
    <UsersSection />
  </Section>
</SettingsLayout>
