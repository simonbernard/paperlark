<script lang="ts">
  import Monitor from "@lucide/svelte/icons/monitor";
  import RefreshCw from "@lucide/svelte/icons/refresh-cw";
  import { onMount } from "svelte";
  import { m } from "../../paraglide/messages";
  import { message, request, send } from "../api";
  import { signOut, type Session } from "../auth/session";
  import { formatDateTime } from "../format";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import ItemRow from "../ui/ItemRow.svelte";
  import List from "../ui/List.svelte";
  import Section from "../ui/Section.svelte";
  import PasswordSection from "./PasswordSection.svelte";
  import SettingsLayout from "./SettingsLayout.svelte";

  let { onSignedOut }: { onSignedOut: () => void } = $props();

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
      if (session.current) {
        await signOut();
        onSignedOut();
      } else {
        await send(`/api/auth/sessions/${session.id}`, "DELETE");
        await loadSessions();
      }
    } catch (caught) {
      sessionsError = message(caught);
    } finally {
      ending = null;
    }
  }

  function describe(session: Session): string {
    const used = session.last_used_at ? formatDateTime(session.last_used_at) : m.settings_account_session_never();
    const created = formatDateTime(session.created_at);
    return session.kind === "device"
      ? m.settings_account_session_device_meta({ created, used })
      : m.settings_account_session_meta({ created, used });
  }
</script>

<SettingsLayout title={m.settings_account_title()}>
  <Section heading={m.settings_account_sign_in()} level={2} spacing="loose">
    <PasswordSection {email} onChanged={loadSessions} />
  </Section>

  <Section heading={m.settings_account_devices()} level={2} spacing="loose">
    {#if sessionsError}<Alert>{sessionsError}</Alert>{/if}
    <List gap="md">
      {#each sessions as session (session.id)}
        <ItemRow
          label={session.label}
          badge={session.current ? m.settings_account_this_browser() : undefined}
          meta={describe(session)}
          icon={session.kind === "device" ? RefreshCw : Monitor}
        >
          {#snippet actions()}
            <Button variant="secondary" disabled={ending === session.id} onclick={() => end(session)}>{m.settings_account_sign_out()}</Button>
          {/snippet}
        </ItemRow>
      {/each}
    </List>
  </Section>
</SettingsLayout>
