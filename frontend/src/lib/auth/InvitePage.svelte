<script lang="ts">
  import { onMount, tick } from "svelte";
  import { message, send } from "../api";
  import Button from "../ui/Button.svelte";
  import TextField from "../ui/TextField.svelte";
  import AuthLayout from "./AuthLayout.svelte";
  import { browserLabel } from "./session";
  import { newPasswordError, PASSWORD_HINT, reason, repeatError } from "./validation";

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
  let form = $state<HTMLFormElement>();

  onMount(async () => {
    try {
      invitation = await send("/api/auth/invitations/lookup", "POST", { token });
    } catch (caught) {
      error = reason(message(caught));
    }
  });

  async function accept(event: SubmitEvent) {
    event.preventDefault();
    error = "";
    fieldErrors = { password: newPasswordError(password), repeated: repeatError(password, repeated) };
    if (fieldErrors.password || fieldErrors.repeated) {
      await tick();
      form?.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus();
      return;
    }
    saving = true;
    try {
      await send("/api/auth/invitations/accept", "POST", { token, password, label: browserLabel() });
      onSignedIn();
    } catch (caught) {
      error = reason(message(caught));
    } finally {
      saving = false;
    }
  }
</script>

<AuthLayout
  eyebrow="INVITATION"
  title={invitation ? `Join ${invitation.tenant_name}.` : "Join Paperlark."}
  lead={invitation ? `Choose a password for ${invitation.email}.` : error ? "Ask for a new invitation link." : "Checking your invitation…"}
  {error}
>
  {#if invitation}
    <form bind:this={form} onsubmit={accept} novalidate>
      <!-- Lets password managers save the password under the right account. -->
      <input type="email" autocomplete="username" value={invitation.email} readonly hidden />
      <TextField
        label="Password" type="password" bind:value={password} required autocomplete="new-password" hint={PASSWORD_HINT}
        error={fieldErrors.password} oninput={() => (fieldErrors.password = undefined)}
      />
      <TextField
        label="Repeat password" type="password" bind:value={repeated} required autocomplete="new-password"
        error={fieldErrors.repeated} oninput={() => (fieldErrors.repeated = undefined)}
      />
      <Button type="submit" fullWidth disabled={saving}>
        {saving ? "Creating account…" : "Create account"}
        {#snippet trailing()}→{/snippet}
      </Button>
    </form>
  {:else if error}
    <p class="help"><Button variant="secondary" onclick={onLeave}>Go to sign in</Button></p>
  {/if}
</AuthLayout>
