<script lang="ts">
  import FolderOpen from "@lucide/svelte/icons/folder-open";
  import Globe from "@lucide/svelte/icons/globe";
  import Trash from "@lucide/svelte/icons/trash-2";
  import Alert from "$frontend/lib/ui/Alert.svelte";
  import Button from "$frontend/lib/ui/Button.svelte";
  import IconButton from "$frontend/lib/ui/IconButton.svelte";
  import Note from "$frontend/lib/ui/Note.svelte";
  import type { Library } from "$frontend/lib/api";
  import { m } from "$frontend/paraglide/messages";
  import { answerDeletion, message, openResult, reveal, syncNow, trashRefused } from "./core";
  import Page from "./Page.svelte";
  import { sync, type Attention } from "./sync.svelte";

  const LIBRARIES: Library[] = ["documents", "photos"];
  let busy = $state(false);
  const groups = $derived(
    LIBRARIES.map((library) => ({
      library,
      items: sync.attention.filter((item) => item.library === library),
      question: sync.questions.includes(library),
    })).filter((group) => group.items.length || group.question),
  );
  let error = $state("");

  function label(library: Library): string {
    return library === "documents" ? m.desktop_search_documents() : m.desktop_search_photos();
  }

  function name(path: string): string {
    return path.split("/").pop() || m.desktop_attention_no_file();
  }

  /** The folder the file is in, or the library for its top level. */
  function folder(library: Library, path: string): string {
    const parts = path.split("/").slice(0, -1);
    return parts.length ? parts.join(" / ") : label(library);
  }

  function reason(item: Attention): string {
    if (item.kind === "in_the_way") return m.desktop_attention_in_the_way();
    const why = message({ code: item.code });
    return `${why} ${item.kind === "failed" ? m.desktop_attention_not_sent() : m.desktop_attention_refused_again()}`;
  }

  async function run(action: () => Promise<void>) {
    busy = true;
    error = "";
    try {
      await action();
    } catch (caught) {
      error = message(caught);
    } finally {
      busy = false;
    }
  }
</script>

<Page title={m.desktop_nav_attention()}>
  {#if error}<Alert>{error}</Alert>{/if}
  {#if !sync.count}
    <Note>{m.desktop_attention_none()}</Note>
  {/if}
  {#each groups as { library, items, question } (library)}
    <section class="library" aria-label={label(library)}>
      <h2>{label(library)}</h2>
      {#if question}
        <div class="question">
          <Note tone="error">{m.desktop_sync_everything_gone()}</Note>
          <div class="buttons">
            <Button variant="danger" disabled={busy} onclick={() => run(() => answerDeletion(library, true))}>{m.desktop_sync_delete_on_server()}</Button>
            <Button variant="secondary" disabled={busy} onclick={() => run(() => answerDeletion(library, false))}>{m.desktop_sync_restore()}</Button>
          </div>
        </div>
      {/if}
      {#if items.length}
        <ul class="items">
          {#each items as item (`${item.kind}:${item.path}:${item.code}`)}
            <li class="item">
              <div class="text">
                <span class="name">{name(item.path)}</span>
                <Note size="caption">{item.path ? `${folder(library, item.path)} · ` : ""}{reason(item)}</Note>
              </div>
              <div class="buttons">
                {#if item.kind === "failed"}
                  <Button variant="secondary" disabled={busy} onclick={() => run(syncNow)}>{m.desktop_attention_retry()}</Button>
                {/if}
                {#if item.path}
                  <IconButton label={m.desktop_show_in_folder()} size="md" variant="ghost" disabled={busy} onclick={() => run(() => reveal(library, item.path))}>
                    <FolderOpen size={16} aria-hidden="true" />
                  </IconButton>
                {/if}
                {#if item.kind === "refused" && item.document}
                  <IconButton label={m.desktop_open_in_web()} size="md" variant="ghost" disabled={busy} onclick={() => run(() => openResult(item.document ?? "", library))}>
                    <Globe size={16} aria-hidden="true" />
                  </IconButton>
                {:else if item.kind === "refused"}
                  <IconButton label={m.desktop_attention_trash()} size="md" variant="ghost" disabled={busy} onclick={() => run(() => trashRefused(library, item.path))}>
                    <Trash size={16} aria-hidden="true" />
                  </IconButton>
                {/if}
              </div>
            </li>
          {/each}
        </ul>
      {/if}
    </section>
  {/each}
</Page>

<style>
  .library {
    display: grid;
    gap: .75rem;
    padding: 1rem 1.1rem;
    border-radius: var(--radius-md);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
  }
  h2 { margin: 0; font-size: var(--type-body); font-weight: var(--weight-semibold); }
  .question { display: grid; gap: .6rem; }
  .items { display: grid; margin: 0; padding: 0; list-style: none; }
  .item { display: flex; align-items: center; gap: 1rem; padding: .6rem 0; border-top: 1px solid var(--color-line); }
  .item:first-child { border-top: none; padding-top: 0; }
  .text { display: grid; gap: .15rem; min-width: 0; flex: 1; }
  .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--type-small); font-weight: var(--weight-medium); }
  .buttons { display: flex; flex-wrap: wrap; align-items: center; gap: .35rem; }
</style>
