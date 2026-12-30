<script lang="ts">
  import { onMount } from "svelte";
  import { m } from "../../paraglide/messages";
  import { message, send } from "../api";
  import Button from "../ui/Button.svelte";
  import Form from "../ui/Form.svelte";
  import TextField from "../ui/TextField.svelte";
  import AuthLayout from "./AuthLayout.svelte";
  import { browserLabel } from "./session";
  import { newPasswordError, passwordHint, repeatError } from "./validation";

  type Props = {
    token: string;
    onSignedIn: () => void;
    onLeave: () => void;
  };

  let { token, onSignedIn, onLeave }: Props = $props();

  let invitation = $state<{ email: string; tenant_name: string } | null>(null);
  let password = $state("");
  let repeated = $state("");
  let error = $state("");
  let fieldErrors = $state<{ password?: string; repeated?: string }>({});
  let saving = $state(false);

  onMount(async () => {
    try {
      invitation = await send("/api/auth/invitations/lookup", "POST", { token });
    } catch (caught) {
      error = message(caught);
    }
  });

  async function accept() {
    error = "";
    fieldErrors = { password: newPasswordError(password), repeated: repeatError(password, repeated) };
    if (fieldErrors.password || fieldErrors.repeated) return;
    saving = true;
    try {
      await send("/api/auth/invitations/accept", "POST", { token, password, label: browserLabel() });
      onSignedIn();
    } catch (caught) {
      error = message(caught);
    } finally {
      saving = false;
    }
  }
</script>

<AuthLayout
  eyebrow={m.auth_invite_eyebrow()}
  title={invitation ? m.auth_invite_title({ library: invitation.tenant_name }) : m.auth_invite_title_unknown()}
  lead={invitation ? m.auth_invite_lead({ email: invitation.email }) : error ? m.auth_invite_lead_failed() : m.auth_invite_lead_checking()}
  {error}
>
  {#if invitation}
    <Form onsubmit={accept}>
      <!-- Lets password managers save the password under the right account. -->
      <input type="email" autocomplete="username" value={invitation.email} readonly hidden />
      <TextField
        label={m.auth_password()} type="password" bind:value={password} required autocomplete="new-password" hint={passwordHint()}
        error={fieldErrors.password} oninput={() => (fieldErrors.password = undefined)}
      />
      <TextField
        label={m.auth_repeat_password()} type="password" bind:value={repeated} required autocomplete="new-password"
        error={fieldErrors.repeated} oninput={() => (fieldErrors.repeated = undefined)}
      />
      <Button type="submit" fullWidth disabled={saving}>
        {saving ? m.auth_invite_submitting() : m.auth_invite_submit()}
        {#snippet trailing()}→{/snippet}
      </Button>
    </Form>
  {:else if error}
    <Button variant="secondary" onclick={onLeave}>{m.auth_invite_leave()}</Button>
  {/if}
</AuthLayout>
