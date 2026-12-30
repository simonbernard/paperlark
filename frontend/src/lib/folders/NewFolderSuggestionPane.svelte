<script lang="ts">
  import FileText from "@lucide/svelte/icons/file-text";
  import { m } from "../../paraglide/messages";
  import { message, send, type NewFolderGroup } from "../api";
  import { rootName } from "../shell/navigation";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Note from "../ui/Note.svelte";
  import Pane from "../ui/Pane.svelte";
  import Section from "../ui/Section.svelte";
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
  const where = $derived([rootName(), ...suggestion.path.split("/")].join(" / "));
  const name = $derived(suggestion.path.split("/").pop() ?? suggestion.path);
  // The lead around the highlighted path; a placeholder marks where the path goes in the sentence.
  const MARK = "\u0000";
  const lead = $derived(m.folders_suggestion_lead({ count, where: MARK }).split(MARK));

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
      error = message(caught);
    } finally {
      busy = false;
    }
  }
</script>

<Pane title={m.folders_suggestion_title({ name })} label={m.folders_suggestion_label()} {onClose}>
  {#if error}<Alert>{error}</Alert>{/if}

  <p class="lead">
    {lead[0]}<strong>{where}</strong>{lead[1]}
  </p>

  <div class="actions">
    <Button disabled={busy} onclick={() => decide(true)}>{m.folders_suggestion_accept({ count })}</Button>
    <Button variant="secondary" disabled={busy} onclick={() => decide(false)}>{m.common_dismiss()}</Button>
  </div>

  <Section heading={m.common_documents()}>
    <ul class="documents">
      {#each suggestion.documents as document (document.id)}
        <li class="document">
          <FileText size={18} aria-hidden="true" />
          <span class="text">
            <span class="name">{document.name}</span>
            {#if document.reason}<Note size="caption">{document.reason}</Note>{/if}
          </span>
        </li>
      {/each}
    </ul>
  </Section>

  <Note size="caption">{m.folders_suggestion_note()}</Note>
</Pane>

<style>
  .lead { margin: 0; font-size: var(--type-small); line-height: 1.6; }
  .actions { display: flex; flex-wrap: wrap; gap: .5rem; }
  .documents { display: grid; gap: .75rem; }
  .document { display: flex; align-items: flex-start; gap: .6rem; }
  .document :global(svg) { flex: none; margin-top: .1rem; color: var(--color-muted); }
  .text { min-width: 0; display: grid; gap: .15rem; }
  .name { font-size: var(--type-small); overflow-wrap: anywhere; }
</style>
