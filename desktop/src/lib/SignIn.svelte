<script lang="ts">
  import { emailError } from "$frontend/lib/auth/validation";
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import Button from "$frontend/lib/ui/Button.svelte";
  import Form from "$frontend/lib/ui/Form.svelte";
  import TextField from "$frontend/lib/ui/TextField.svelte";
  import { m } from "$frontend/paraglide/messages";
  import { message, signIn, type Account } from "./core";

  type Props = {
    onSignedIn: (account: Account) => void;
    /** Shown above the form, e.g. after the session was revoked or the server not told. */
    notice?: string;
    /** Prefilled with the last server, so signing in again only needs the password. */
    server?: string;
    email?: string;
  };

  let { onSignedIn, notice = "", server = $bindable(""), email = $bindable("") }: Props = $props();

  let password = $state("");
  let error = $state("");
  let fieldErrors = $state<{ server?: string; email?: string; password?: string }>({});
  let signingIn = $state(false);

  async function submit() {
    error = "";
    fieldErrors = {
      server: server.trim() ? undefined : m.desktop_server_missing(),
      email: emailError(email),
      password: password ? undefined : m.auth_login_password_missing(),
    };
    if (fieldErrors.server || fieldErrors.email || fieldErrors.password) return;
    signingIn = true;
    try {
      onSignedIn(await signIn(server, email, password));
    } catch (caught) {
      error = message(caught);
    } finally {
      password = "";
      signingIn = false;
    }
  }
</script>

<section class="sign-in" aria-labelledby="sign-in-title">
  <h1 id="sign-in-title">{m.desktop_sign_in_title()}</h1>
  <p class="lead">{m.desktop_sign_in_lead()}</p>
  {#if notice && !error}<p class="notice">{notice}</p>{/if}
  {#if error}<Alert>{error}</Alert>{/if}
  <Form onsubmit={submit}>
    <TextField
      label={m.desktop_server()} bind:value={server} required autocomplete="url" inputmode="url"
      spellcheck="false" autocapitalize="off" placeholder={m.desktop_server_placeholder()}
      hint={m.desktop_server_hint()} error={fieldErrors.server} oninput={() => (fieldErrors.server = undefined)}
    />
    <TextField
      label={m.auth_email()} type="email" bind:value={email} required autocomplete="email" placeholder={m.auth_email_placeholder()}
      error={fieldErrors.email} oninput={() => (fieldErrors.email = undefined)}
    />
    <TextField
      label={m.auth_password()} type="password" bind:value={password} required autocomplete="current-password"
      placeholder={m.auth_login_password_placeholder()}
      error={fieldErrors.password} oninput={() => (fieldErrors.password = undefined)}
    />
    <Button type="submit" fullWidth disabled={signingIn}>
      {signingIn ? m.auth_login_submitting() : m.auth_login_submit()}
      {#snippet trailing()}→{/snippet}
    </Button>
  </Form>
</section>

<style>
  .sign-in { display: grid; gap: 1.25rem; }
  h1 {
    margin: 0;
    font-family: var(--font-heading);
    font-size: var(--type-heading);
    font-weight: var(--weight-regular);
    letter-spacing: var(--tracking-heading);
  }
  .lead, .notice { margin: -.5rem 0 0; color: var(--color-muted); font-size: var(--type-small); line-height: 1.6; }
  .notice { margin: 0; padding: .75rem .9rem; border-radius: var(--radius-sm); background: var(--color-accent-soft); color: var(--color-ink); }
</style>
