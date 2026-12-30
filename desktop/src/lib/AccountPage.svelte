<script lang="ts">
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import Button from "$frontend/lib/ui/Button.svelte";
  import { m } from "$frontend/paraglide/messages";
  import type { Account } from "./core";
  import Page from "./Page.svelte";

  type Props = {
    account: Account;
    onSignOut: () => void;
    signingOut: boolean;
    /** Why signing out failed. */
    error?: string;
  };

  let { account, onSignOut, signingOut, error = "" }: Props = $props();
  const host = $derived(new URL(account.server).host);
</script>

<Page title={m.desktop_nav_account()}>
  {#if error}<Alert>{error}</Alert>{/if}
  <dl>
    <dt>{m.desktop_server()}</dt>
    <dd>{host}</dd>
    <dt>{m.auth_email()}</dt>
    <dd>{account.email}</dd>
  </dl>
  <div class="actions">
    <Button variant="secondary" onclick={onSignOut} disabled={signingOut}>
      {signingOut ? m.desktop_signing_out() : m.desktop_sign_out()}
    </Button>
  </div>
</Page>

<style>
  dl { display: grid; grid-template-columns: auto 1fr; gap: .5rem 1rem; margin: 0; font-size: var(--type-small); }
  dt { color: var(--color-muted); }
  dd { margin: 0; overflow-wrap: anywhere; }
  .actions { display: flex; }
</style>
