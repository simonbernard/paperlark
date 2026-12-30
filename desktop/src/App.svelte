<script lang="ts">
  import { setLanguage } from "$frontend/lib/i18n.svelte";
  import Logo from "$frontend/lib/ui/Logo.svelte";
  import Spinner from "$frontend/lib/ui/Spinner.svelte";
  import { m } from "$frontend/paraglide/messages";
  import { loadAccount, message, setTrayMenu, signOut, type Account } from "./lib/core";
  import Shell from "./lib/Shell.svelte";
  import SignIn from "./lib/SignIn.svelte";

  let account = $state<Account | null>(null);
  let loading = $state(true);
  let signingOut = $state(false);
  let notice = $state("");
  let error = $state("");
  // Kept after signing out, so signing in again only needs the password.
  let server = $state("");
  let email = $state("");

  function show(signedIn: Account) {
    account = signedIn;
    server = signedIn.server.replace(/\/$/, "");
    email = signedIn.email;
    notice = "";
    if (signedIn.language) setLanguage(signedIn.language);
  }

  async function load() {
    try {
      const saved = await loadAccount();
      if (saved) show(saved);
    } catch (caught) {
      notice = message(caught);
    } finally {
      loading = false;
    }
  }

  async function leave() {
    signingOut = true;
    error = "";
    try {
      const revoked = await signOut();
      account = null;
      notice = revoked ? "" : m.desktop_signed_out_locally();
    } catch (caught) {
      error = message(caught);
    } finally {
      signingOut = false;
    }
  }

  // The tray menu follows the account and the interface language.
  $effect(() => {
    if (loading) return;
    setTrayMenu({
      status: account ? m.desktop_tray_signed_in({ email: account.email }) : m.desktop_tray_signed_out(),
      open: m.desktop_tray_open(),
      search: account ? m.desktop_tray_search() : null,
      browser: account ? m.desktop_tray_browser() : null,
      quit: m.desktop_tray_quit(),
    }).catch(() => { /* The tray keeps its previous menu. */ });
  });

  load();
</script>

{#if loading}
  <div class="centered"><Spinner label={m.desktop_loading()} /></div>
{:else if account}
  <Shell {account} onSignOut={leave} {signingOut} {error} />
{:else}
  <main class="sign-in">
    <header><Logo size="sm" /></header>
    <SignIn onSignedIn={show} {notice} bind:server bind:email />
  </main>
{/if}

<style>
  .centered { min-height: 100vh; display: grid; place-items: center; }
  .sign-in {
    display: grid;
    gap: 2rem;
    align-content: start;
    max-width: 26rem;
    margin: 0 auto;
    padding: 1.75rem 2rem 2rem;
  }
</style>
