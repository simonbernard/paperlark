<script lang="ts">
  import { onMount } from "svelte";
  import { LIBRARIES, REQUEST, message, request, type Folder, type Library } from "./api";

  type Attribute = { key: string; value: string; source: string; value_date: string | null; value_number: string | null };
  type Step = {
    step: string;
    status: "succeeded" | "skipped" | "pending" | "failed";
    error_code?: string;
    message?: string;
    format?: string;
    mime_type?: string;
    sha256?: string;
    archive_path?: string;
    size_bytes?: number;
    technical_data?: Record<string, unknown>;
    preview_path?: string;
    reused?: boolean;
    page_count?: number;
    sources?: Record<string, number>;
    kind?: "document" | "photo";
    facts?: { partner_id: string | null; partner_name: string | null; filename: string | null; attributes: Attribute[]; tags: string[] };
    model?: string;
    prompt_version?: number;
    document_id?: string;
    library?: Library;
    filename?: string;
    location?: string;
    kept?: boolean;
    folders?: string[];
    suggested?: string[];
    new_folder?: string | null;
    outdated?: boolean;
    added?: number;
    removed?: number;
    chunk_count?: number;
  };
  type Upload = {
    upload_id: string;
    original_filename: string;
    size_bytes: number;
    state: "received" | "processing" | "waiting" | "filed" | "failed";
    steps: Step[];
  };

  const RECENT_KEY = "paperlark.recentUploads";
  let uploads = $state<Upload[]>([]);
  let folders = $state<Folder[]>([]);

  // The server dates photos by the client's local wall-clock time, like EXIF.
  function localTime(milliseconds: number): string {
    const date = new Date(milliseconds);
    const pad = (value: number) => String(value).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  }
  let error = $state<string | null>(null);
  let busy = $state<string | null>(null);
  let file = $state<File | null>(null);
  let library = $state<Library>("documents");
  let target = $state<"inbox" | "root" | "folder">("inbox");
  let folder = $state("");
  let previewTexts = $state<Record<string, string>>({});

  function recentIds(): string[] {
    try { return JSON.parse(localStorage.getItem(RECENT_KEY) ?? "[]"); } catch { return []; }
  }

  function remember(id: string) {
    localStorage.setItem(RECENT_KEY, JSON.stringify([id, ...recentIds().filter((item) => item !== id)].slice(0, 10)));
  }

  async function load() {
    const loaded: Upload[] = [];
    const kept: string[] = [];
    for (const id of recentIds()) {
      try {
        loaded.push(await request<Upload>(`/api/uploads/${id}`));
        kept.push(id);
      } catch (caught) {
        if (!message(caught).startsWith("HTTP 404")) kept.push(id);
      }
    }
    localStorage.setItem(RECENT_KEY, JSON.stringify(kept));
    uploads = loaded;
    try { folders = await request<Folder[]>("/api/folders"); } catch { /* shown elsewhere */ }
  }

  async function upload() {
    if (!file) return;
    error = null;
    busy = "upload";
    const params = new URLSearchParams({ filename: file.name, library, modified_at: localTime(file.lastModified) });
    if (target === "inbox") params.set("inbox", "true");
    if (target === "folder" && library === "documents" && folder.trim()) params.set("folder", folder.trim());
    try {
      const created = await request<Upload>(`/api/uploads?${params}`, {
        method: "POST",
        headers: { ...REQUEST, "Content-Type": file.type || "application/octet-stream" },
        body: file,
      });
      remember(created.upload_id);
      uploads = [created, ...uploads.filter((item) => item.upload_id !== created.upload_id)];
    } catch (caught) {
      error = message(caught);
    } finally {
      busy = null;
    }
  }

  async function runStep(item: Upload, step: string) {
    error = null;
    busy = `${item.upload_id}/${step}`;
    try {
      await request(`/api/uploads/${item.upload_id}/steps/${step}`, { method: "POST", headers: REQUEST });
    } catch (caught) {
      error = message(caught);
    } finally {
      busy = null;
      await load();
    }
  }

  async function loadTextPreview(item: Upload) {
    try {
      const response = await fetch(`/api/uploads/${item.upload_id}/preview`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      previewTexts = { ...previewTexts, [item.upload_id]: await response.text() };
    } catch (caught) {
      error = message(caught);
    }
  }

  function where(item: Upload): string | null {
    const registered = item.steps.find((step) => step.step === "register_document" && step.location);
    if (!registered) return null;
    return `${LIBRARIES[registered.library ?? "documents"]}: ${registered.location} / ${registered.filename}`;
  }

  const labels = { succeeded: "Succeeded", failed: "Failed", skipped: "Skipped", pending: "Not run" };

  onMount(() => {
    void load();
    const timer = window.setInterval(() => {
      if (!busy && uploads.some((item) => item.state === "received" || item.state === "processing")) void load();
    }, 3000);
    return () => window.clearInterval(timer);
  });
</script>

{#if error}<p class="error" role="alert">{error}</p>{/if}
<form onsubmit={(event) => { event.preventDefault(); void upload(); }}>
  <input type="file" onchange={(event) => { file = event.currentTarget.files?.[0] ?? null; }} />
  <label>
    Library
    <select bind:value={library}>
      <option value="documents">{LIBRARIES.documents}</option>
      <option value="photos">{LIBRARIES.photos}</option>
    </select>
  </label>
  <label>
    Target
    <select bind:value={target}>
      <option value="inbox">Inbox (named and filed automatically)</option>
      <option value="root">Root (keeps its name)</option>
      {#if library === "documents"}<option value="folder">Folder (keeps its name)</option>{/if}
    </select>
  </label>
  {#if target === "folder" && library === "documents"}
    <label>
      Folder path (created if missing)
      <input list="folder-paths" placeholder="e.g. Auto/Versicherung" bind:value={folder} />
      <datalist id="folder-paths">{#each folders as item (item.id)}<option value={item.path}></option>{/each}</datalist>
    </label>
  {/if}
  <button type="submit" disabled={!file || busy !== null || (target === "folder" && library === "documents" && !folder.trim())}>
    {busy === "upload" ? "Uploading…" : "Upload"}
  </button>
</form>

<h3>Recent uploads</h3>
{#if uploads.length === 0}<p>No uploads yet.</p>{/if}
{#each uploads as item (item.upload_id)}
  <article>
    <p>
      <strong>{item.original_filename}</strong> · {item.size_bytes} bytes ·
      <span class={item.state === "failed" ? "error" : ""}>{item.state}</span>
      {#if where(item)}<br />{where(item)}{/if}
    </p>
    <details open>
      <summary>Steps</summary>
      <ol class="steps">
        {#each item.steps as step (step.step)}
          <li>
            <code>{step.step}</code>
            <span>{labels[step.status]}{step.reused ? " (reused)" : ""}</span>
            <button onclick={() => runStep(item, step.step)} disabled={busy !== null}>
              {busy === `${item.upload_id}/${step.step}` ? "Running…" : "Run"}
            </button>
            <div class="details">
              {#if step.format || step.mime_type}<p>Format: <strong>{step.format ?? "?"}</strong> · {step.mime_type ?? "?"}</p>{/if}
              {#if step.sha256}
                <p>SHA-256: <code>{step.sha256}</code><br />Original: <code>{step.archive_path}</code> · {step.size_bytes} bytes · {step.reused ? "existing original reused" : "new original stored"}</p>
              {/if}
              {#if step.technical_data}
                <details><summary>Technical metadata</summary><pre>{JSON.stringify(step.technical_data, null, 2)}</pre></details>
              {/if}
              {#if step.preview_path}
                {#if step.preview_path.endsWith(".jpg")}
                  <img src={`/api/uploads/${item.upload_id}/preview`} alt={`Preview of ${item.original_filename}`} />
                {:else if previewTexts[item.upload_id] !== undefined}
                  <pre class="preview">{previewTexts[item.upload_id]}</pre>
                {:else}
                  <button onclick={() => loadTextPreview(item)}>Show text preview</button>
                {/if}
              {/if}
              {#if step.page_count !== undefined}
                <p>{step.page_count} page(s) · {Object.entries(step.sources ?? {}).map(([source, count]) => `${source}: ${count}`).join(", ")}{#if step.kind} · Kind: <strong>{step.kind}</strong>{/if}</p>
              {/if}
              {#if step.facts}
                <p>Partner: <strong>{step.facts.partner_name ?? "(none)"}</strong><br />Proposed file name: <code>{step.facts.filename}</code></p>
                {#if step.facts.attributes.length}
                  <table>
                    <thead><tr><th>Key</th><th>Value</th><th>Typed</th><th>Source</th></tr></thead>
                    <tbody>
                      {#each step.facts.attributes as attribute (attribute.key)}
                        <tr><td><code>{attribute.key}</code></td><td>{attribute.value}</td><td>{attribute.value_date ?? attribute.value_number ?? ""}</td><td>{attribute.source}</td></tr>
                      {/each}
                    </tbody>
                  </table>
                {/if}
                {#if step.facts.tags.length}<p>Tags: {#each step.facts.tags as tag (tag)}<span class="tag">{tag}</span>{/each}</p>{/if}
              {/if}
              {#if step.step === "register_document" && step.location}
                <p>{LIBRARIES[step.library ?? "documents"]}: {step.location} / <strong>{step.filename}</strong>{#if step.kept}<br />Known document{/if}</p>
              {/if}
              {#if step.folders}
                <p>Folders: {step.folders.length ? step.folders.join(", ") : "(none)"} · +{step.added} / −{step.removed}</p>
                {#if step.suggested?.length}<p>Suggested: {step.suggested.join(", ")}</p>{/if}
                {#if step.new_folder}<p>Suggested new folder: {step.new_folder}</p>{/if}
                {#if step.outdated}<p><small>Folders changed meanwhile; the library job matches it again.</small></p>{/if}
              {/if}
              {#if step.chunk_count !== undefined}<p>{step.chunk_count} chunk(s)</p>{/if}
              {#if step.model}<p><small>Model: {step.model}{step.prompt_version ? ` · prompt v${step.prompt_version}` : ""}</small></p>{/if}
              {#if step.message}
                <p class={step.status === "failed" ? "error" : ""}>{#if step.error_code}<code>{step.error_code}</code>: {/if}{step.message}</p>
              {/if}
            </div>
          </li>
        {/each}
      </ol>
    </details>
  </article>
{/each}

<style>
  form { display: flex; align-items: end; gap: .75rem; flex-wrap: wrap; }
  label { display: grid; gap: .4rem; }
  article { background: white; border: 1px solid #dfe3e6; border-radius: .4rem; padding: .5rem 1rem; margin-bottom: .75rem; }
  .steps { padding-left: 1.5rem; }
  .steps li { padding: .35rem 0; overflow-wrap: anywhere; }
  .steps span { margin: 0 .75rem; }
  .details p { margin: .3rem 0; }
  .details img { display: block; max-width: 320px; max-height: 320px; margin: .3rem 0; border: 1px solid #dfe3e6; }
  .details table { border-collapse: collapse; font-size: .9rem; margin: .3rem 0; }
  .details th, .details td { text-align: left; padding: .1rem .75rem .1rem 0; vertical-align: top; }
  pre { overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font-size: .85rem; }
  .preview { background: #f5f6f7; padding: .5rem; max-height: 320px; }
  .tag { display: inline-block; background: #e4e9ee; border-radius: .3rem; padding: 0 .4rem; margin-right: .3rem; }
  .error { color: #a12525; }
</style>
