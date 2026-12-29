<script lang="ts">
  import { message, send } from "../api";
  import { newPasswordError, PASSWORD_HINT, reason, repeatError } from "../auth/validation";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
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

  async function change(event: SubmitEvent) {
    event.preventDefault();
    error = "";
    note = "";
    fieldErrors = {
      current: current ? undefined : "Enter your current password.",
      password: newPasswordError(password),
      repeated: repeatError(password, repeated),
    };
    if (Object.values(fieldErrors).some(Boolean)) return;
    saving = true;
    try {
      await send("/api/auth/password", "PUT", { current_password: current, new_password: password });
      current = password = repeated = "";
      note = "Password changed. Your other devices are signed out.";
      onChanged();
    } catch (caught) {
      error = reason(message(caught));
    } finally {
      saving = false;
    }
  }
</script>

{#if error}<Alert>{error}</Alert>{/if}
<form class="form" onsubmit={change} novalidate>
  <TextField label="Email" type="email" value={email} autocomplete="username" readonly />
  <TextField
    label="Current password" type="password" bind:value={current} autocomplete="current-password"
    error={fieldErrors.current} oninput={() => (fieldErrors.current = undefined)}
  />
  <TextField
    label="New password" type="password" bind:value={password} autocomplete="new-password" hint={PASSWORD_HINT}
    error={fieldErrors.password} oninput={() => (fieldErrors.password = undefined)}
  />
  <TextField
    label="Repeat new password" type="password" bind:value={repeated} autocomplete="new-password"
    error={fieldErrors.repeated} oninput={() => (fieldErrors.repeated = undefined)}
  />
  <FormActions status={note}>
    <Button type="submit" disabled={saving || !current || !password}>{saving ? "Changing…" : "Change password"}</Button>
  </FormActions>
</form>

<style>
  .form { display: grid; gap: 1.25rem; }
</style>
