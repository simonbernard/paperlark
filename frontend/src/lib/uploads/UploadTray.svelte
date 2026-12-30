<script lang="ts">
  import CircleAlert from "@lucide/svelte/icons/circle-alert";
  import { m } from "../../paraglide/messages";
  import { message } from "../api";
  import FloatingPanel from "../ui/FloatingPanel.svelte";
  import Spinner from "../ui/Spinner.svelte";
  import { uploads } from "./uploads.svelte";

  // Only files still on their way show here; once the server has them, they appear in the
  // list of the place they go to.
  const failed = $derived(uploads.transfers.filter((item) => item.status === "failed").length);
  const title = $derived(
    uploads.sending
      ? m.uploads_tray_uploading({ count: uploads.sending })
      : m.uploads_tray_failed_count({ count: failed }),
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
              {:else}<Spinner />{/if}
            </span>
            <span class="text">
              <span class="name">{item.name}</span>
              <span class="status">{item.status === "failed"
                ? (item.error !== undefined ? message(item.error) : m.uploads_tray_failed())
                : m.uploads_tray_uploading_to({ target: item.target })}</span>
            </span>
          </li>
        {/each}
      </ul>
    </FloatingPanel>
  </div>
{/if}

<style>
  .tray { position: fixed; right: 1.5rem; bottom: 1.5rem; z-index: var(--z-tray); }
  .list { display: grid; gap: .15rem; }
  .item { display: flex; align-items: flex-start; gap: .7rem; padding: .55rem .5rem; border-radius: var(--radius-sm); }
  .icon { display: grid; flex: none; margin-top: .1rem; color: var(--color-muted); }
  .failed .icon, .failed .status { color: var(--color-error); }
  .text { min-width: 0; display: grid; gap: .1rem; }
  .name { overflow: hidden; font-size: var(--type-small); text-overflow: ellipsis; white-space: nowrap; }
  .status { color: var(--color-muted); font-size: var(--type-caption); line-height: 1.4; overflow-wrap: anywhere; }
</style>
