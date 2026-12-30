<script lang="ts">
  import { onMount } from "svelte";
  import { ApiError, message, request } from "./lib/api";
  import InvitePage from "./lib/auth/InvitePage.svelte";
  import LoginPage from "./lib/auth/LoginPage.svelte";
  import SetupPage from "./lib/auth/SetupPage.svelte";
  import { loadLibraryLanguage } from "./lib/i18n.svelte";
  import AppShell from "./lib/shell/AppShell.svelte";
  import Alert from "./lib/ui/Alert.svelte";

  type View =
    | { kind: "loading" }
    | { kind: "setup" }
    | { kind: "invite"; token: string }
    | { kind: "login" }
    | { kind: "shell" }
    | { kind: "error"; message: string };

  let view = $state<View>({ kind: "loading" });
  async function signedIn() {
    // An invitation link is used up; continue at the home page.
    if (window.location.pathname === "/invite") history.replaceState(null, "", "/");
    // The interface speaks the library's language from the first screen on.
    await loadLibraryLanguage();
    view = { kind: "shell" };
  }

  function leaveInvitation() {
    history.replaceState(null, "", "/");
    void start();
  }

  async function start() {
    try {
      const response = await fetch("/api/auth/me");
      if (response.status === 401) {
        const setup = await request<{ required: boolean }>("/api/auth/setup");
        view = { kind: setup.required ? "setup" : "login" };
      } else if (!response.ok) {
        throw new ApiError(response.status, "The session could not be loaded");
      } else {
        await signedIn();
      }
    } catch (caught) {
      view = { kind: "error", message: message(caught) };
    }
  }

  onMount(() => {
    // The token is in the fragment, which browsers do not send to the server.
    if (window.location.pathname === "/invite") view = { kind: "invite", token: window.location.hash.slice(1) };
    else void start();
  });
</script>

{#if view.kind === "setup"}
  <SetupPage onSignedIn={signedIn} />
{:else if view.kind === "invite"}
  <InvitePage token={view.token} onSignedIn={signedIn} onLeave={leaveInvitation} />
{:else if view.kind === "login"}
  <LoginPage onSignedIn={signedIn} />
{:else if view.kind === "shell"}
  <AppShell onSignedOut={() => (view = { kind: "login" })} />
{:else if view.kind === "error"}
  <div class="status"><Alert>{view.message}</Alert></div>
{/if}

<style>
  .status { max-width: 32rem; margin: 4rem auto; padding: 0 1rem; }
</style>
