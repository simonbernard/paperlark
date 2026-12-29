<script lang="ts">
  import { tick } from "svelte";
  import { message, send } from "../api";
  import Button from "../ui/Button.svelte";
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
  let form: HTMLFormElement;

  function validate() {
    return {
      email: emailError(email),
      password: password ? undefined : "Enter your password.",
    };
  }

  function failure(caught: unknown): string {
    const text = message(caught);
    if (text.startsWith("HTTP 401")) {
      return "Email or password is incorrect. After five failed attempts, the account is locked for 15 minutes.";
    }
    return text;
  }

  async function signIn(event: SubmitEvent) {
    event.preventDefault();
    error = "";
    fieldErrors = validate();
    if (fieldErrors.email || fieldErrors.password) {
      await tick();
      form.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus();
      return;
    }
    signingIn = true;
    try {
      const user = await send<{ email: string }>("/api/auth/login", "POST", { email, password, label: browserLabel() });
      onSignedIn(user.email);
    } catch (caught) {
      error = failure(caught);
    } finally {
      password = "";
      signingIn = false;
    }
  }
</script>

<AuthLayout eyebrow="YOUR ACCOUNT" title="Sign in to Paperlark." lead="Access your shared library." {error}>
  <!-- novalidate: our own messages replace the browser's validation bubbles. -->
  <form bind:this={form} onsubmit={signIn} novalidate>
    <TextField
      label="Email" type="email" bind:value={email} required autocomplete="email" placeholder="you@example.com"
      error={fieldErrors.email} oninput={() => (fieldErrors.email = undefined)}
    />
    <TextField
      label="Password" type="password" bind:value={password} required autocomplete="current-password" placeholder="Your password"
      error={fieldErrors.password} oninput={() => (fieldErrors.password = undefined)}
    />
    <Button type="submit" fullWidth disabled={signingIn}>
      {signingIn ? "Signing in…" : "Sign in"}
      {#snippet trailing()}→{/snippet}
    </Button>
  </form>
  <p class="help">Need an account? Ask someone who has one to invite you.</p>
</AuthLayout>
