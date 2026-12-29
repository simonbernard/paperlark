<script lang="ts">
  import CircleAlert from "@lucide/svelte/icons/circle-alert";
  import LoaderCircle from "@lucide/svelte/icons/loader-circle";
  import FloatingPanel from "../ui/FloatingPanel.svelte";
  import { uploads } from "./uploads.svelte";

  // Only files still on their way show here; once the server has them, they appear in the
  // list of the place they go to.
  const failed = $derived(uploads.transfers.filter((item) => item.status === "failed").length);
  const title = $derived(
    uploads.sending
      ? `Uploading ${uploads.sending} ${uploads.sending === 1 ? "file" : "files"}`
      : `${failed} ${failed === 1 ? "upload" : "uploads"} failed`,
  );
</script>

{#if uploads.transfers.length}
  <div class="tray">
    <FloatingPanel {title} onClose={uploads.sending ? undefined : () => uploads.clearFailed()}>
      <ul class="list">
        {#each uploads.transfers as item (item.key)}
          <li class={["item", item.status]}>
            <span class="icon">
              {#if item.status === "failed"}<CircleAlert size={18} aria-hidden="true" />
              {:else}<LoaderCircle class="spin" size={18} aria-hidden="true" />{/if}
            </span>
            <span class="text">
              <span class="name">{item.name}</span>
              <span class="status">{item.status === "failed" ? (item.detail ?? "Failed") : `Uploading to ${item.target}…`}</span>
            </span>
          </li>
        {/each}
      </ul>
    </FloatingPanel>
  </div>
{/if}

<style>
  .tray { position: fixed; right: 1.5rem; bottom: 1.5rem; z-index: 40; }
  .list { display: grid; gap: .15rem; margin: 0; padding: 0; list-style: none; }
  .item { display: flex; align-items: flex-start; gap: .7rem; padding: .55rem .5rem; border-radius: var(--radius-sm); }
  .icon { display: grid; flex: none; margin-top: .1rem; color: var(--color-muted); }
  .failed .icon, .failed .status { color: var(--color-error); }
  .text { min-width: 0; display: grid; gap: .1rem; }
  .name { overflow: hidden; font-size: var(--type-small); text-overflow: ellipsis; white-space: nowrap; }
  .status { color: var(--color-muted); font-size: var(--type-caption); line-height: 1.4; overflow-wrap: anywhere; }
  .icon :global(.spin) { animation: spin 1s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .icon :global(.spin) { animation: none; } }
</style>
