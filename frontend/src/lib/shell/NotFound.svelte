<script lang="ts">
  import { m } from "../../paraglide/messages";
  import Button from "../ui/Button.svelte";
  import Note from "../ui/Note.svelte";
  import PageHeader from "../ui/PageHeader.svelte";
  import { rootName } from "./navigation";

  type Props = {
    /** To the archive, the top of the folders. */
    onHome: () => void;
    /** To the documents library's start page. */
    onDocuments: () => void;
  };

  let { onHome, onDocuments }: Props = $props();
</script>

<div class="missing page">
  <PageHeader title={m.shell_not_found_title()} crumbs={[{ key: "home", label: m.common_documents(), onclick: onDocuments }]} />
  <Note size="body">{m.shell_not_found_text()}</Note>
  <Button variant="link" onclick={onHome}>{m.shell_not_found_go({ name: rootName() })}</Button>
</div>

<style>
  .missing { display: grid; justify-items: start; gap: .75rem; }
</style>
