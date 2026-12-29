<script lang="ts">
  import { onMount } from "svelte";
  import { message, request, send } from "../api";
  import { emailError, reason } from "../auth/validation";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import TextField from "../ui/TextField.svelte";

  type User = { id: string; email: string; current: boolean };
  type Invitation = { id: string; email: string; expires_at: string };

  let users = $state<User[]>([]);
  let invitations = $state<Invitation[]>([]);
  let error = $state("");
  let email = $state("");
  let emailProblem = $state<string | undefined>();
  /** Links made while the page is open, by email: the server keeps only their hashes. */
  let links = $state<Record<string, string>>({});
  let copied = $state<string | null>(null);
  /** The invitation whose link is shown because the browser could not copy it. */
  let uncopied = $state<string | null>(null);
  let busy = $state(false);
  /** The user whose removal awaits confirmation. */
  let removing = $state<string | null>(null);

  onMount(() => void load());

  async function load() {
    try {
      [users, invitations] = await Promise.all([
        request<User[]>("/api/users"),
        request<Invitation[]>("/api/users/invitations"),
      ]);
    } catch (caught) {
      error = reason(message(caught));
    }
  }

  async function change(action: () => Promise<void>) {
    busy = true;
    error = "";
    try {
      await action();
    } catch (caught) {
      error = reason(message(caught));
    } finally {
      busy = false;
      removing = null;
      await load();
    }
  }

  function createLink(address: string) {
    return change(async () => {
      const invitation = await send<Invitation & { token: string }>("/api/users/invitations", "POST", { email: address });
      links[invitation.email] = `${window.location.origin}/invite#${invitation.token}`;
      copied = uncopied = null;
      email = "";
    });
  }

  function invite(event: SubmitEvent) {
    event.preventDefault();
    emailProblem = emailError(email);
    if (!emailProblem) void createLink(email);
  }

  function revoke(invitation: Invitation) {
    return change(async () => {
      await send(`/api/users/invitations/${invitation.id}`, "DELETE");
      delete links[invitation.email];
    });
  }

  function remove(user: User) {
    return change(async () => {
      await send(`/api/users/${user.id}`, "DELETE");
      // Removing a user also withdraws the invitations they created.
      links = {};
    });
  }

  async function copy(address: string) {
    try {
      await navigator.clipboard.writeText(links[address]);
      copied = address;
      uncopied = null;
    } catch {
      uncopied = address;
    }
  }

  function day(value: string): string {
    return new Date(value).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  }
</script>

{#if error}<Alert>{error}</Alert>{/if}
<p class="note">Everyone here can see the whole library and add or remove users.</p>
<ul class="list">
  {#each users as user (user.id)}
    <li class="row">
      <span class="text">
        <span class="label">{user.email}{#if user.current} <span class="meta">&nbsp;(you)</span>{/if}</span>
      </span>
      {#if user.current}
        <!-- Nobody removes themselves, so the library always keeps a user. -->
      {:else if removing === user.id}
        <Button variant="danger" disabled={busy} onclick={() => remove(user)}>Remove access</Button>
        <Button variant="secondary" onclick={() => (removing = null)}>Cancel</Button>
      {:else}
        <Button variant="secondary" aria-label={`Remove ${user.email}`} onclick={() => (removing = user.id)}>Remove</Button>
      {/if}
    </li>
  {/each}
  {#each invitations as invitation (invitation.id)}
    <li class="row">
      <span class="text">
        <span class="label">{invitation.email}</span>
        <span class="meta">Invited · link expires {day(invitation.expires_at)}</span>
      </span>
      {#if links[invitation.email]}
        <Button variant="secondary" onclick={() => copy(invitation.email)}>{copied === invitation.email ? "Copied" : "Copy link"}</Button>
      {:else}
        <Button variant="secondary" disabled={busy} onclick={() => createLink(invitation.email)}>New link</Button>
      {/if}
      <Button variant="secondary" disabled={busy} onclick={() => revoke(invitation)}>Revoke</Button>
      {#if uncopied === invitation.email}
        <div class="uncopied">
          <TextField
            label={`Invitation link for ${invitation.email}`} value={links[invitation.email]} readonly
            hint="Could not copy. Select the link and copy it yourself."
            onfocus={(event) => event.currentTarget.select()}
          />
        </div>
      {/if}
    </li>
  {/each}
</ul>

<form class="form" onsubmit={invite} novalidate>
  <TextField
    label="Invite by email" type="email" bind:value={email} autocomplete="off" placeholder="name@example.com"
    hint="Paperlark sends no email: copy the link and share it privately."
    error={emailProblem} oninput={() => (emailProblem = undefined)}
  />
  <div><Button type="submit" disabled={busy || !email}>Create invitation link</Button></div>
</form>

<style>
  .note { margin: 0; color: var(--color-muted); font-size: var(--type-small); }
  .list { display: grid; gap: .5rem; margin: 0; padding: 0; list-style: none; }
  .row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: .75rem;
    padding: .75rem 1rem;
    border-radius: var(--radius-sm);
    background: var(--color-background);
  }
  .text { display: grid; flex: 1; gap: .15rem; min-width: 0; }
  .label { font-weight: 600; overflow-wrap: anywhere; }
  .meta { color: var(--color-muted); font-size: var(--type-small); font-weight: 400; }
  .form { display: grid; gap: .75rem; }
  .uncopied { flex-basis: 100%; }
</style>
