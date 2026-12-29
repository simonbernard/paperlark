<script lang="ts">
  import FileText from "@lucide/svelte/icons/file-text";
  import { message, send, type NewFolderGroup } from "../api";
  import { ROOT_NAME } from "../shell/navigation";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Pane from "../ui/Pane.svelte";
  import { folders } from "./folders.svelte";

  type Props = {
    suggestion: NewFolderGroup;
    onClose: () => void;
    /** Decided: the folder was created (its ID) or the suggestion dismissed (null). */
    onDecided: (folderId: string | null) => void;
  };

  let { suggestion, onClose, onDecided }: Props = $props();

  let busy = $state(false);
  let error = $state("");

  const count = $derived(suggestion.documents.length);
  const where = $derived([ROOT_NAME, ...suggestion.path.split("/")].join(" / "));
  const name = $derived(suggestion.path.split("/").pop() ?? suggestion.path);

  async function decide(accept: boolean) {
    busy = true;
    error = "";
    try {
      if (accept) {
        const created = await send<{ id: string }>("/api/suggestions/new-folders/accept", "POST", { path: suggestion.path });
        await folders.load();
        onDecided(created.id);
      } else {
        await send("/api/suggestions/new-folders/dismiss", "POST", { path: suggestion.path });
        onDecided(null);
      }
    } catch (caught) {
      error = message(caught).replace(/^HTTP \d+: /, "");
    } finally {
      busy = false;
    }
  }
</script>

<Pane title={`New folder: ${name}`} label="Suggested folder" {onClose}>
  {#if error}<Alert>{error}</Alert>{/if}

  <p class="lead">
    Paperlark suggests a new folder <strong>{where}</strong> for {count} {count === 1 ? "document" : "documents"}
    that fit no existing folder.
  </p>

  <div class="actions">
    <Button disabled={busy} onclick={() => decide(true)}>Create folder and file {count === 1 ? "it" : `all ${count}`}</Button>
    <Button variant="secondary" disabled={busy} onclick={() => decide(false)}>Dismiss</Button>
  </div>

  <section class="section">
    <h3 class="heading">Documents</h3>
    <ul class="documents">
      {#each suggestion.documents as document (document.id)}
        <li class="document">
          <FileText size={18} aria-hidden="true" />
          <span class="text">
            <span class="name">{document.name}</span>
            {#if document.reason}<span class="why">{document.reason}</span>{/if}
          </span>
        </li>
      {/each}
    </ul>
  </section>

  <p class="note">Dismissed folders aren't suggested again. You can still create them yourself.</p>
</Pane>

<style>
  .lead { margin: 0; font-size: var(--type-small); line-height: 1.6; }
  .actions { display: flex; flex-wrap: wrap; gap: .5rem; }
  .section { display: grid; gap: .6rem; }
  .heading {
    margin: 0;
    color: var(--color-muted);
    font-size: var(--type-caption);
    font-weight: 700;
    letter-spacing: .14em;
    text-transform: uppercase;
  }
  .documents { display: grid; gap: .75rem; margin: 0; padding: 0; list-style: none; }
  .document { display: flex; align-items: flex-start; gap: .6rem; }
  .document :global(svg) { flex: none; margin-top: .1rem; color: var(--color-muted); }
  .text { min-width: 0; display: grid; gap: .15rem; }
  .name { font-size: var(--type-small); overflow-wrap: anywhere; }
  .why { color: var(--color-muted); font-size: var(--type-caption); line-height: 1.4; }
  .note { margin: 0; color: var(--color-muted); font-size: var(--type-caption); }
</style>
