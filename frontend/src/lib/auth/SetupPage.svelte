<script lang="ts">
  import { tick } from "svelte";
  import { message, send } from "../api";
  import Button from "../ui/Button.svelte";
  import TextField from "../ui/TextField.svelte";
  import AuthLayout from "./AuthLayout.svelte";
  import { browserLabel } from "./session";
  import { emailError, newPasswordError, PASSWORD_HINT, reason, repeatError } from "./validation";

  let { onSignedIn }: { onSignedIn: () => void } = $props();

  let name = $state("");
  let email = $state("");
  let password = $state("");
  let repeated = $state("");
  let error = $state("");
  let fieldErrors = $state<{ name?: string; email?: string; password?: string; repeated?: string }>({});
  let saving = $state(false);
  let form: HTMLFormElement;

  async function setUp(event: SubmitEvent) {
    event.preventDefault();
    error = "";
    fieldErrors = {
      name: name.trim() ? undefined : "Enter a name.",
      email: emailError(email),
      password: newPasswordError(password),
      repeated: repeatError(password, repeated),
    };
    if (Object.values(fieldErrors).some(Boolean)) {
      await tick();
      form.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus();
      return;
    }
    saving = true;
    try {
      await send("/api/auth/setup", "POST", { name, email, password, label: browserLabel() });
      onSignedIn();
    } catch (caught) {
      error = reason(message(caught));
    } finally {
      saving = false;
    }
  }
</script>

<AuthLayout eyebrow="WELCOME" title="Set up Paperlark." lead="Name your library and create the first account." {error}>
  <form bind:this={form} onsubmit={setUp} novalidate>
    <TextField
      label="Household, team, or organization" bind:value={name} required maxlength={255} autocomplete="organization" placeholder="Smith family"
      error={fieldErrors.name} oninput={() => (fieldErrors.name = undefined)}
    />
    <TextField
      label="Your email" type="email" bind:value={email} required autocomplete="email" placeholder="you@example.com"
      error={fieldErrors.email} oninput={() => (fieldErrors.email = undefined)}
    />
    <TextField
      label="Password" type="password" bind:value={password} required autocomplete="new-password" hint={PASSWORD_HINT}
      error={fieldErrors.password} oninput={() => (fieldErrors.password = undefined)}
    />
    <TextField
      label="Repeat password" type="password" bind:value={repeated} required autocomplete="new-password"
      error={fieldErrors.repeated} oninput={() => (fieldErrors.repeated = undefined)}
    />
    <Button type="submit" fullWidth disabled={saving}>
      {saving ? "Setting up…" : "Get started"}
      {#snippet trailing()}→{/snippet}
    </Button>
  </form>
  <p class="help">You can invite others later in the workspace settings.</p>
</AuthLayout>
