<script lang="ts">
  import Activity from "@lucide/svelte/icons/activity";
  import CircleUser from "@lucide/svelte/icons/circle-user";
  import CircleAlert from "@lucide/svelte/icons/circle-alert";
  import Folder from "@lucide/svelte/icons/folder";
  import History from "@lucide/svelte/icons/history";
  import Search from "@lucide/svelte/icons/search";
  import Settings from "@lucide/svelte/icons/settings";
  import Logo from "$frontend/lib/ui/Logo.svelte";
  import NavItem from "$frontend/lib/ui/NavItem.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import { m } from "$frontend/paraglide/messages";
  import AccountPage from "./AccountPage.svelte";
  import ActivityPage from "./ActivityPage.svelte";
  import AttentionPage from "./AttentionPage.svelte";
  import type { Account } from "./core";
  import FoldersPage from "./FoldersPage.svelte";
  import GeneralPage from "./GeneralPage.svelte";
  import Page from "./Page.svelte";
  import SearchPage from "./SearchPage.svelte";
  import StatusPage from "./StatusPage.svelte";
  import { sync } from "./sync.svelte";

  type Props = {
    account: Account;
    onSignOut: () => void;
    signingOut: boolean;
    error: string;
  };

  let { account, onSignOut, signingOut, error }: Props = $props();

  type Section = "status" | "attention" | "activity" | "folders" | "search" | "account" | "general";
  let section = $state<Section>("status");
  sync.start();

  const items = $derived([
    { id: "status", label: m.desktop_nav_status(), icon: Activity },
    { id: "attention", label: m.desktop_nav_attention(), icon: CircleAlert, count: sync.count },
    { id: "activity", label: m.desktop_nav_activity(), icon: History },
    { id: "folders", label: m.desktop_nav_folders(), icon: Folder },
    { id: "search", label: m.desktop_nav_search(), icon: Search },
    { id: "account", label: m.desktop_nav_account(), icon: CircleUser },
    { id: "general", label: m.desktop_nav_general(), icon: Settings },
  ] as const);
</script>

<div class="shell">
  <nav aria-label={m.shell_navigation()}>
    <div class="logo"><Logo size="sm" /></div>
    <ul class="items">
      {#each items as item (item.id)}
        <NavItem label={item.label} icon={item.icon} count={"count" in item ? item.count : undefined} active={section === item.id} onclick={() => (section = item.id)} />
      {/each}
    </ul>
  </nav>
  <main>
    {#if section === "status"}
      <StatusPage {account} onShowAttention={() => (section = "attention")} />
    {:else if section === "attention"}
      <AttentionPage />
    {:else if section === "activity"}
      <ActivityPage />
    {:else if section === "folders"}
      <FoldersPage />
    {:else if section === "search"}
      <SearchPage />
    {:else if section === "account"}
      <AccountPage {account} {onSignOut} {signingOut} {error} />
    {:else}
      <GeneralPage />
    {/if}
  </main>
</div>

<style>
  .shell { min-height: 100vh; display: grid; grid-template-columns: 13.5rem 1fr; }
  nav {
    display: grid;
    align-content: start;
    gap: 1.5rem;
    padding: 1.25rem .85rem;
    background: var(--color-surface-muted);
    box-shadow: var(--shadow-side);
  }
  .logo { padding: 0 .55rem; }
  .items { display: grid; gap: .15rem; }
  main { padding: 1.75rem 2.25rem 2rem; overflow: auto; }
</style>
