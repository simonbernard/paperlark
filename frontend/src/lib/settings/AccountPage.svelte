<script lang="ts">
  import Monitor from "@lucide/svelte/icons/monitor";
  import RefreshCw from "@lucide/svelte/icons/refresh-cw";
  import { onMount } from "svelte";
  import { message, request, send } from "../api";
  import { signOut } from "../auth/session";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import PasswordSection from "./PasswordSection.svelte";
  import SettingsLayout from "./SettingsLayout.svelte";
  import SettingsSection from "./SettingsSection.svelte";

  type Session = {
    id: string;
    label: string;
    kind: "browser" | "device";
    created_at: string;
    last_used_at: string | null;
    current: boolean;
  };

  type Props = {
    onSignedOut: () => void;
  };

  let { onSignedOut }: Props = $props();

  let email = $state("");
  let sessions = $state<Session[]>([]);
  let sessionsError = $state("");
  let ending = $state<string | null>(null);

  onMount(() => {
    request<{ email: string }>("/api/auth/me").then((me) => (email = me.email)).catch(() => {});
    void loadSessions();
  });

  async function loadSessions() {
    try {
      sessions = await request<Session[]>("/api/auth/sessions");
      sessionsError = "";
    } catch (caught) {
      sessionsError = message(caught);
    }
  }

  async function end(session: Session) {
    ending = session.id;
    try {
      await send(`/api/auth/sessions/${session.id}`, "DELETE");
      await loadSessions();
    } catch (caught) {
      sessionsError = message(caught);
    } finally {
      ending = null;
    }
  }

  async function handleSignOut() {
    try {
      await signOut();
      onSignedOut();
    } catch (caught) {
      sessionsError = message(caught);
    }
  }

  function when(value: string | null): string {
    if (!value) return "never";
    return new Date(value).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  }
</script>

<SettingsLayout title="Account">
  <SettingsSection heading="Sign-in">
    <PasswordSection {email} onChanged={loadSessions} />
  </SettingsSection>

  <SettingsSection heading="Signed-in devices">
    {#if sessionsError}<Alert>{sessionsError}</Alert>{/if}
    <ul class="sessions">
      {#each sessions as session (session.id)}
        <li class="session">
          <span class="icon">
            {#if session.kind === "device"}<RefreshCw size={18} aria-hidden="true" />{:else}<Monitor size={18} aria-hidden="true" />{/if}
          </span>
          <span class="text">
            <span class="label">
              {session.label}
              {#if session.current}<span class="current">This browser</span>{/if}
            </span>
            <span class="meta">
              {session.kind === "device" ? "Sync client · " : ""}signed in {when(session.created_at)} · last used {when(session.last_used_at)}
            </span>
          </span>
          <Button
            variant="secondary"
            disabled={ending === session.id}
            onclick={() => (session.current ? handleSignOut() : end(session))}
          >Sign out</Button>
        </li>
      {/each}
    </ul>
  </SettingsSection>
</SettingsLayout>

<style>
  .sessions { display: grid; gap: .5rem; margin: 0; padding: 0; list-style: none; }
  .session {
    display: flex;
    align-items: center;
    gap: 1rem;
    padding: .75rem 1rem;
    border-radius: var(--radius-sm);
    background: var(--color-background);
  }
  .icon { display: grid; flex: none; place-items: center; color: var(--color-muted); }
  .text { display: grid; flex: 1; gap: .15rem; min-width: 0; }
  .label { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; font-weight: 600; }
  .current {
    padding: .1rem .5rem;
    border-radius: 999px;
    background: var(--color-accent-soft);
    color: var(--color-accent-hover);
    font-size: var(--type-small);
    font-weight: 600;
  }
  .meta { color: var(--color-muted); font-size: var(--type-small); }
</style>
