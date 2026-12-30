<script lang="ts">
  import { m } from "../../paraglide/messages";
  import { message, send } from "../api";
  import { newPasswordError, passwordHint, repeatError } from "../auth/validation";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Form from "../ui/Form.svelte";
  import FormActions from "../ui/FormActions.svelte";
  import TextField from "../ui/TextField.svelte";

  let { email, onChanged }: { email: string; onChanged: () => void } = $props();

  let current = $state("");
  let password = $state("");
  let repeated = $state("");
  let error = $state("");
  let note = $state("");
  let fieldErrors = $state<{ current?: string; password?: string; repeated?: string }>({});
  let saving = $state(false);

  async function change() {
    error = "";
    note = "";
    fieldErrors = {
      current: current ? undefined : m.settings_password_current_missing(),
      password: newPasswordError(password),
      repeated: repeatError(password, repeated),
    };
    if (Object.values(fieldErrors).some(Boolean)) return;
    saving = true;
    try {
      await send("/api/auth/password", "PUT", { current_password: current, new_password: password });
      current = password = repeated = "";
      note = m.settings_password_changed();
      onChanged();
    } catch (caught) {
      error = message(caught);
    } finally {
      saving = false;
    }
  }
</script>

{#if error}<Alert>{error}</Alert>{/if}
<Form onsubmit={change}>
  <TextField label={m.settings_password_email()} type="email" value={email} autocomplete="username" readonly />
  <TextField
    label={m.settings_password_current()} type="password" bind:value={current} autocomplete="current-password"
    error={fieldErrors.current} oninput={() => (fieldErrors.current = undefined)}
  />
  <TextField
    label={m.settings_password_new()} type="password" bind:value={password} autocomplete="new-password" hint={passwordHint()}
    error={fieldErrors.password} oninput={() => (fieldErrors.password = undefined)}
  />
  <TextField
    label={m.settings_password_repeat()} type="password" bind:value={repeated} autocomplete="new-password"
    error={fieldErrors.repeated} oninput={() => (fieldErrors.repeated = undefined)}
  />
  <FormActions status={note}>
    <Button type="submit" disabled={saving || !current || !password}>{saving ? m.settings_password_changing() : m.settings_password_change()}</Button>
  </FormActions>
</Form>
