<script lang="ts">
  import type { Snippet } from "svelte";
  import { m } from "../../paraglide/messages";
  import PageHeader from "../ui/PageHeader.svelte";

  type Props = {
    title: string;
    /** The page's sections; see Section with level 2 and loose spacing. */
    children: Snippet;
  };

  let { title, children }: Props = $props();
</script>

<div class="settings page">
  <PageHeader {title} crumbs={[{ key: "settings", label: m.shell_settings() }]} />
  {@render children()}
</div>

<style>
  .settings { display: grid; gap: 2.5rem; }
</style>
