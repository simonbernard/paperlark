<script lang="ts">
  import { m } from "../../paraglide/messages";
  import { message, send } from "../api";
  import Button from "../ui/Button.svelte";
  import Form from "../ui/Form.svelte";
  import TextField from "../ui/TextField.svelte";
  import AuthLayout from "./AuthLayout.svelte";
  import { browserLabel } from "./session";
  import { emailError } from "./validation";

  let { onSignedIn }: { onSignedIn: (email: string) => void } = $props();

  let email = $state("");
  let password = $state("");
  let error = $state("");
  let fieldErrors = $state<{ email?: string; password?: string }>({});
  let signingIn = $state(false);

  async function signIn() {
    error = "";
    fieldErrors = { email: emailError(email), password: password ? undefined : m.auth_login_password_missing() };
    if (fieldErrors.email || fieldErrors.password) return;
    signingIn = true;
    try {
      const user = await send<{ email: string }>("/api/auth/login", "POST", { email, password, label: browserLabel() });
      onSignedIn(user.email);
    } catch (caught) {
      error = message(caught);
    } finally {
      password = "";
      signingIn = false;
    }
  }
</script>

<AuthLayout eyebrow={m.auth_login_eyebrow()} title={m.auth_login_title()} lead={m.auth_login_lead()} {error}>
  <Form onsubmit={signIn}>
    <TextField
      label={m.auth_email()} type="email" bind:value={email} required autocomplete="email" placeholder={m.auth_email_placeholder()}
      error={fieldErrors.email} oninput={() => (fieldErrors.email = undefined)}
    />
    <TextField
      label={m.auth_password()} type="password" bind:value={password} required autocomplete="current-password" placeholder={m.auth_login_password_placeholder()}
      error={fieldErrors.password} oninput={() => (fieldErrors.password = undefined)}
    />
    <Button type="submit" fullWidth disabled={signingIn}>
      {signingIn ? m.auth_login_submitting() : m.auth_login_submit()}
      {#snippet trailing()}→{/snippet}
    </Button>
  </Form>
  {#snippet help()}{m.auth_login_help()}{/snippet}
</AuthLayout>
