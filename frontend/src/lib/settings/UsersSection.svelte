<script lang="ts">
  import { onMount } from "svelte";
  import { m } from "../../paraglide/messages";
  import { message, request, send } from "../api";
  import { emailError } from "../auth/validation";
  import { formatDate } from "../format";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Form from "../ui/Form.svelte";
  import ItemRow from "../ui/ItemRow.svelte";
  import List from "../ui/List.svelte";
  import Note from "../ui/Note.svelte";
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
      error = message(caught);
    }
  }

  async function change(action: () => Promise<void>) {
    busy = true;
    error = "";
    try {
      await action();
    } catch (caught) {
      error = message(caught);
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

  function invite() {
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
</script>

{#if error}<Alert>{error}</Alert>{/if}
<Note>{m.settings_users_note()}</Note>
<List gap="md">
  {#each users as user (user.id)}
    <ItemRow label={user.email} badge={user.current ? m.settings_users_you() : undefined}>
      {#snippet actions()}
        {#if user.current}
          <!-- Nobody removes themselves, so the library always keeps a user. -->
        {:else if removing === user.id}
          <Button variant="danger" disabled={busy} onclick={() => remove(user)}>{m.settings_users_remove_access()}</Button>
          <Button variant="secondary" onclick={() => (removing = null)}>{m.common_cancel()}</Button>
        {:else}
          <Button variant="secondary" aria-label={m.settings_users_remove_user({ email: user.email })} onclick={() => (removing = user.id)}>{m.common_remove()}</Button>
        {/if}
      {/snippet}
    </ItemRow>
  {/each}
  {#each invitations as invitation (invitation.id)}
    <ItemRow label={invitation.email} meta={m.settings_users_invited({ date: formatDate(invitation.expires_at) })}>
      {#snippet actions()}
        {#if links[invitation.email]}
          <Button variant="secondary" onclick={() => copy(invitation.email)}>{copied === invitation.email ? m.settings_users_copied() : m.settings_users_copy_link()}</Button>
        {:else}
          <Button variant="secondary" disabled={busy} onclick={() => createLink(invitation.email)}>{m.settings_users_new_link()}</Button>
        {/if}
        <Button variant="secondary" disabled={busy} onclick={() => revoke(invitation)}>{m.settings_users_revoke()}</Button>
      {/snippet}
      {#if uncopied === invitation.email}
        <TextField
          label={m.settings_users_link_label({ email: invitation.email })} value={links[invitation.email]} readonly
          hint={m.settings_users_copy_failed()}
          onfocus={(event) => event.currentTarget.select()}
        />
      {/if}
    </ItemRow>
  {/each}
</List>

<Form onsubmit={invite} spacing="tight">
  <TextField
    label={m.settings_users_invite()} type="email" bind:value={email} autocomplete="off" placeholder={m.settings_users_invite_placeholder()}
    hint={m.settings_users_invite_hint()}
    error={emailProblem} oninput={() => (emailProblem = undefined)}
  />
  <div><Button type="submit" disabled={busy || !email}>{m.settings_users_create_link()}</Button></div>
</Form>
