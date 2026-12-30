<script lang="ts">
  import { m } from "../../paraglide/messages";
  import { message, send } from "../api";
  import { languageOptions, locale, setLanguage } from "../i18n.svelte";
  import Button from "../ui/Button.svelte";
  import Form from "../ui/Form.svelte";
  import Select from "../ui/Select.svelte";
  import TextField from "../ui/TextField.svelte";
  import AuthLayout from "./AuthLayout.svelte";
  import { browserLabel } from "./session";
  import { emailError, newPasswordError, passwordHint, repeatError } from "./validation";

  let { onSignedIn }: { onSignedIn: () => void } = $props();

  let name = $state("");
  let email = $state("");
  let password = $state("");
  let repeated = $state("");
  let error = $state("");
  let fieldErrors = $state<{ name?: string; email?: string; password?: string; repeated?: string }>({});
  let saving = $state(false);

  async function setUp() {
    error = "";
    fieldErrors = {
      name: name.trim() ? undefined : m.auth_setup_name_missing(),
      email: emailError(email),
      password: newPasswordError(password),
      repeated: repeatError(password, repeated),
    };
    if (Object.values(fieldErrors).some(Boolean)) return;
    saving = true;
    try {
      await send("/api/auth/setup", "POST", { name, email, password, language: locale(), label: browserLabel() });
      onSignedIn();
    } catch (caught) {
      error = message(caught);
    } finally {
      saving = false;
    }
  }
</script>

<AuthLayout eyebrow={m.auth_setup_eyebrow()} title={m.auth_setup_title()} lead={m.auth_setup_lead()} {error}>
  <Form onsubmit={setUp}>
    <!-- The interface switches at once, so the rest of the form reads in the chosen language. -->
    <Select
      label={m.auth_setup_language()} bind:value={() => locale(), setLanguage} options={languageOptions()}
      hint={m.auth_setup_language_hint()}
    />
    <TextField
      label={m.auth_setup_name()} bind:value={name} required maxlength={255} autocomplete="organization" placeholder={m.auth_setup_name_placeholder()}
      error={fieldErrors.name} oninput={() => (fieldErrors.name = undefined)}
    />
    <TextField
      label={m.auth_setup_email()} type="email" bind:value={email} required autocomplete="email" placeholder={m.auth_email_placeholder()}
      error={fieldErrors.email} oninput={() => (fieldErrors.email = undefined)}
    />
    <TextField
      label={m.auth_password()} type="password" bind:value={password} required autocomplete="new-password" hint={passwordHint()}
      error={fieldErrors.password} oninput={() => (fieldErrors.password = undefined)}
    />
    <TextField
      label={m.auth_repeat_password()} type="password" bind:value={repeated} required autocomplete="new-password"
      error={fieldErrors.repeated} oninput={() => (fieldErrors.repeated = undefined)}
    />
    <Button type="submit" fullWidth disabled={saving}>
      {saving ? m.auth_setup_submitting() : m.auth_setup_submit()}
      {#snippet trailing()}→{/snippet}
    </Button>
  </Form>
  {#snippet help()}{m.auth_setup_help()}{/snippet}
</AuthLayout>
