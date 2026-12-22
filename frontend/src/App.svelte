<script lang="ts">
  import { onMount } from "svelte";

  type Job = {
    id: string;
    kind: string;
    status: string;
    attempts: number;
    max_attempts: number;
    created_at: string;
    last_error: string | null;
    [key: string]: unknown;
  };
  type JobPage = { items: Job[]; has_more: boolean };
  type PipelineStep = {
    step: string;
    status: "succeeded" | "not_implemented" | "pending" | "failed";
    format?: string;
    mime_type?: string;
    error_code?: string;
    message?: string;
    sha256?: string;
    archive_path?: string;
    size_bytes?: number;
    reused?: boolean;
    technical_data?: Record<string, unknown>;
    preview_path?: string;
    page_count?: number;
    sources?: Record<string, number>;
    kind?: "document" | "photo";
    facts?: Facts;
    model?: string;
    location?: { folder: string; filename: string; kept: boolean };
    chunk_count?: number;
  };
  type SearchHit = {
    text: string;
    page: number;
    score: number;
    upload_id: string;
    original_filename: string;
    kind: "document" | "photo" | null;
    folder: string | null;
    filename: string | null;
  };
  type Facts = {
    partner_id: string | null;
    partner_name: string | null;
    filename: string | null;
    attributes: { key: string; value: string; source: string }[];
    tags: string[];
  };
  type FilingSettings = {
    settings: { language: string; profile: string };
    saved: boolean;
    languages: string[];
  };
  type ContentPage = {
    page: number;
    text: string;
    description: string | null;
    source: string;
    model: string | null;
  };
  type PipelineUpload = {
    upload_id: string;
    original_filename: string;
    size_bytes: number;
    state: "received" | "processing" | "waiting" | "filed" | "failed";
    storage_path: string;
    steps: PipelineStep[];
  };
  type PipelineSettings = { enabled: boolean; max_upload_bytes: number };

  const pageSize = 25;
  let jobs = $state<Job[]>([]);
  let offset = $state(0);
  let hasMore = $state(false);
  let jobsError = $state<string | null>(null);
  let jobsLoaded = $state(false);
  let jobsRequest = 0;
  let pipelineSettings = $state<PipelineSettings | null>(null);
  let pipelineFile = $state<File | null>(null);
  let pipelineUpload = $state<PipelineUpload | null>(null);
  let pipelineError = $state<string | null>(null);
  let pipelineBusy = $state(false);
  let activeStep = $state<string | null>(null);
  let contentPages = $state<ContentPage[] | null>(null);
  let filing = $state<FilingSettings | null>(null);
  let filingLanguage = $state("de");
  let filingProfile = $state("");
  let filingMessage = $state<string | null>(null);
  let filingBusy = $state(false);
  let filingDirty = $derived(
    !filing?.saved
      || filing.settings.language !== filingLanguage
      || filing.settings.profile !== filingProfile,
  );

  function applyFiling(result: FilingSettings) {
    filing = result;
    filingLanguage = result.settings.language;
    filingProfile = result.settings.profile;
  }

  // Reopen the last tested upload after a page reload.
  const LAST_UPLOAD_KEY = "paperlark.pipeline.lastUpload";

  async function restoreLastUpload() {
    const uploadId = localStorage.getItem(LAST_UPLOAD_KEY);
    if (!uploadId || pipelineUpload) return;
    try {
      pipelineUpload = await getJson<PipelineUpload>(`/api/pipeline/uploads/${uploadId}`);
    } catch (error) {
      if (error instanceof Error && error.message === "HTTP 404") {
        localStorage.removeItem(LAST_UPLOAD_KEY);
      }
    }
  }

  async function loadFiling() {
    try {
      applyFiling(await getJson<FilingSettings>("/api/pipeline/settings"));
    } catch (error) {
      filingMessage = error instanceof Error ? error.message : "Unknown error";
    }
  }

  async function saveFiling() {
    filingBusy = true;
    filingMessage = null;
    try {
      applyFiling(await pipelineJson<FilingSettings>("/api/pipeline/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json", "X-Paperlark-Pipeline": "1" },
        body: JSON.stringify({ language: filingLanguage, profile: filingProfile }),
      }));
    } catch (error) {
      filingMessage = error instanceof Error ? error.message : "Unknown error";
    } finally {
      filingBusy = false;
    }
  }

  function locationPath(item: PipelineStep): string {
    if (!item.location) return "";
    const root = item.kind === "photo" ? "Media library" : "Documents";
    return [root, ...item.location.folder.split("/"), item.location.filename].join(" / ");
  }
  let contentError = $state<string | null>(null);

  async function loadContent() {
    if (!pipelineUpload) return;
    contentError = null;
    try {
      contentPages = await getJson<ContentPage[]>(
        `/api/pipeline/uploads/${pipelineUpload.upload_id}/content`,
      );
    } catch (error) {
      contentError = error instanceof Error ? error.message : "Unknown error";
    }
  }

  let searchQuery = $state("");
  let searchHits = $state<SearchHit[] | null>(null);
  let searchError = $state<string | null>(null);
  let searchBusy = $state(false);

  async function runSearch() {
    searchBusy = true;
    searchError = null;
    try {
      searchHits = await getJson<SearchHit[]>(
        `/api/pipeline/search?q=${encodeURIComponent(searchQuery)}`,
      );
    } catch (error) {
      searchError = error instanceof Error ? error.message : "Unknown error";
    } finally {
      searchBusy = false;
    }
  }

  function hitName(hit: SearchHit): string {
    if (!hit.folder || !hit.filename) return `${hit.original_filename} (not placed)`;
    const root = hit.kind === "photo" ? "Media library" : "Documents";
    return [root, ...hit.folder.split("/"), hit.filename].join(" / ");
  }

  async function loadPipelineSettings() {
    try {
      pipelineSettings = await getJson<PipelineSettings>("/api/pipeline");
    } catch (error) {
      pipelineError = error instanceof Error ? error.message : "Unknown error";
    }
  }

  async function pipelineJson<T>(url: string, options: RequestInit): Promise<T> {
    const response = await fetch(url, options);
    if (!response.ok) {
      const detail = await response.text();
      throw new Error(`HTTP ${response.status}: ${detail}`);
    }
    return response.json();
  }

  async function uploadPipelineFile() {
    if (!pipelineFile || !pipelineSettings) return;
    pipelineError = null;
    if (pipelineFile.size > pipelineSettings.max_upload_bytes) {
      pipelineError = "File exceeds the upload size limit.";
      return;
    }
    pipelineBusy = true;
    pipelineUpload = null;
    contentPages = null;
    try {
      pipelineUpload = await pipelineJson<PipelineUpload>(
        `/api/pipeline/uploads?filename=${encodeURIComponent(pipelineFile.name)}`,
        {
          method: "POST",
          headers: {
            "Content-Type": pipelineFile.type || "application/octet-stream",
            "X-Paperlark-Pipeline": "1",
          },
          body: pipelineFile,
        },
      );
      localStorage.setItem(LAST_UPLOAD_KEY, pipelineUpload.upload_id);
    } catch (error) {
      pipelineError = error instanceof Error ? error.message : "Unknown error";
    } finally {
      pipelineBusy = false;
    }
  }

  async function runPipelineStep(step: string) {
    if (!pipelineUpload) return;
    pipelineError = null;
    pipelineBusy = true;
    activeStep = step;
    if (step === "extract_content") contentPages = null;
    try {
      const result = await pipelineJson<PipelineStep>(
        `/api/pipeline/uploads/${pipelineUpload.upload_id}/steps/${step}`,
        { method: "POST", headers: { "X-Paperlark-Pipeline": "1" } },
      );
      pipelineUpload = {
        ...pipelineUpload,
        steps: pipelineUpload.steps.map((item) => item.step === step ? result : item),
      };
      pipelineUpload = await getJson<PipelineUpload>(
        `/api/pipeline/uploads/${pipelineUpload.upload_id}`,
      );
    } catch (error) {
      pipelineError = error instanceof Error ? error.message : "Unknown error";
      try {
        pipelineUpload = await getJson<PipelineUpload>(
          `/api/pipeline/uploads/${pipelineUpload.upload_id}`,
        );
      } catch {
        pipelineUpload = {
          ...pipelineUpload,
          steps: pipelineUpload.steps.map((item) =>
            item.step === step ? { ...item, status: "failed" } : item),
        };
      }
    } finally {
      pipelineBusy = false;
      activeStep = null;
    }
  }

  async function getJson<T>(url: string): Promise<T> {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  async function loadJobs() {
    const requestId = ++jobsRequest;
    const requestedOffset = offset;
    try {
      const page = await getJson<JobPage>(`/api/jobs?limit=${pageSize}&offset=${requestedOffset}`);
      if (requestId !== jobsRequest || requestedOffset !== offset) return;
      jobs = page.items;
      hasMore = page.has_more;
      jobsError = null;
    } catch (error) {
      if (requestId !== jobsRequest || requestedOffset !== offset) return;
      jobsError = error instanceof Error ? error.message : "Unknown error";
    } finally {
      if (requestId === jobsRequest && requestedOffset === offset) jobsLoaded = true;
    }
  }

  function refresh() {
    void loadJobs();
  }

  function changePage(nextOffset: number) {
    offset = nextOffset;
    jobsLoaded = false;
    void loadJobs();
  }

  onMount(() => {
    refresh();
    void loadPipelineSettings();
    void loadFiling();
    void restoreLastUpload();
    const timer = window.setInterval(refresh, 15000);
    return () => window.clearInterval(timer);
  });
</script>

<main>
  <header>
    <h1>Paperlark</h1>
    <button onclick={refresh}>Refresh</button>
  </header>

  {#if pipelineSettings?.enabled}
    <section>
      <h2>Settings</h2>
      {#if filing}
        <form class="settings" onsubmit={(event) => { event.preventDefault(); void saveFiling(); }}>
          <label>
            File name language
            <select bind:value={filingLanguage}>
              {#each filing.languages as language (language)}
                <option value={language}>{language}</option>
              {/each}
            </select>
          </label>
          <button type="submit" disabled={filingBusy}>Save</button>
          <span class={filingMessage ? "error" : ""}>
            {filingBusy ? "Saving…"
              : filingMessage ? filingMessage
              : filingDirty ? "Unsaved changes."
              : "Saved."}
          </span>
        </form>
        <label class="profile">
          About us (whose archive this is; helps the model pick the right partner)
          <textarea
            rows="3"
            maxlength="4000"
            placeholder="e.g. Miller Carpentry Ltd, 8 employees. Customers are private households; suppliers are timber merchants and tool dealers."
            bind:value={filingProfile}
          ></textarea>
        </label>
      {:else if filingMessage}
        <p class="error">{filingMessage}</p>
      {:else}
        <p>Loading settings…</p>
      {/if}
    </section>
  {/if}

  <section>
    <h2>Pipeline tester</h2>
    {#if pipelineError}
      <p class="error" role="alert">{pipelineError}</p>
    {/if}
    {#if pipelineSettings?.enabled}
      <p>
        Development only. Upload a file to test receipt validation, then run individual
        steps. Step 2 validates formats; step 3 stores the unchanged original by hash.
        Step 4 reads technical metadata and generates image, PDF, or plain-text previews.
        Step 5 extracts text: PDF text layers and plain text directly, images and PDF pages
        without a text layer through the vision model (this can take minutes per page).
        Step 6 extracts facts with the text model: partner, type, date, attributes, tags, and
        a file name proposal. Step 7 places a new file once under partner / year (photos: media
        library / year) with a unique name; a known document keeps its location.
        Step 8 splits the text into chunks and embeds them for semantic search; it needs only
        step 5.
      </p>
      <form onsubmit={(event) => { event.preventDefault(); void uploadPipelineFile(); }}>
        <label>
          Test file (up to {Math.round(pipelineSettings.max_upload_bytes / 1024 / 1024)} MiB)
          <input
            type="file"
            disabled={pipelineBusy}
            onchange={(event) => { pipelineFile = event.currentTarget.files?.[0] ?? null; }}
          />
        </label>
        <button type="submit" disabled={!pipelineFile || pipelineBusy}>
          {pipelineBusy && !activeStep ? "Uploading…" : "Upload and test step 1"}
        </button>
      </form>
      {#if pipelineUpload}
        <p>
          <strong>{pipelineUpload.original_filename}</strong> · {pipelineUpload.size_bytes} bytes
          <br />Upload ID: <code>{pipelineUpload.upload_id}</code>
          <br />State: <strong>{pipelineUpload.state}</strong>
          <br />Stored in: <code>{pipelineUpload.storage_path}</code>
        </p>
        <ol class="pipeline-steps">
          {#each pipelineUpload.steps as item (item.step)}
            <li>
              <code>{item.step}</code>
              <span>{item.status === "succeeded" ? "Succeeded" : item.status === "failed" ? "Failed" : item.status === "pending" ? "Not run" : "Not implemented"}</span>
              <button
                onclick={() => runPipelineStep(item.step)}
                disabled={pipelineBusy
                  || ((pipelineUpload.state === "received" || pipelineUpload.state === "failed") && item.step !== "identify_and_validate" && item.step !== "receive_source")
                  || (!["receive_source", "identify_and_validate", "hash_and_store_original"].includes(item.step)
                    && !pipelineUpload.steps.some((step) => step.step === "hash_and_store_original" && step.status === "succeeded"))
                  || (!["receive_source", "identify_and_validate", "hash_and_store_original", "extract_technical_data"].includes(item.step)
                    && !pipelineUpload.steps.some((step) => step.step === "extract_technical_data" && step.status === "succeeded"))
                  || (!["receive_source", "identify_and_validate", "hash_and_store_original", "extract_technical_data", "extract_content"].includes(item.step)
                    && !pipelineUpload.steps.some((step) => step.step === "extract_content" && step.status === "succeeded"))
                  || (!["receive_source", "identify_and_validate", "hash_and_store_original", "extract_technical_data", "extract_content", "extract_facts"].includes(item.step)
                    && !pipelineUpload.steps.some((step) => step.step === "extract_facts" && step.status === "succeeded"))}
              >{activeStep === item.step ? "Running…" : "Run step"}</button>
              {#if item.format || item.mime_type}
                <p><strong>{item.format}</strong> · {item.mime_type}</p>
              {/if}
              {#if item.technical_data}
                <details open>
                  <summary>Technical metadata</summary>
                  <pre>{JSON.stringify(item.technical_data, null, 2)}</pre>
                </details>
              {/if}
              {#if item.preview_path && item.status === "succeeded"}
                <p>
                  <a href={`/api/pipeline/uploads/${pipelineUpload.upload_id}/preview`} target="_blank" rel="noreferrer">Open preview</a>
                  · <code>{item.preview_path}</code>
                </p>
                {#if item.preview_path.endsWith(".jpg")}
                  <img
                    src={`/api/pipeline/uploads/${pipelineUpload.upload_id}/preview`}
                    alt={`Preview of ${pipelineUpload.original_filename}`}
                    style="max-width: 320px; max-height: 320px"
                  />
                {/if}
              {/if}
              {#if item.step === "extract_content" && item.status === "succeeded"}
                <p>
                  {item.page_count} page(s) ·
                  {Object.entries(item.sources ?? {}).map(([source, count]) => `${source}: ${count}`).join(", ")}
                  {#if item.reused} · Reused text extracted for identical bytes{/if}
                  · <button onclick={loadContent} disabled={pipelineBusy}>Show text</button>
                </p>
                {#if contentError}<p class="error">{contentError}</p>{/if}
                {#if contentPages}
                  {#each contentPages as page (page.page)}
                    <details open={contentPages.length === 1}>
                      <summary>Page {page.page} · {page.source}{page.model ? ` (${page.model})` : ""}</summary>
                      {#if page.description}<p><em>{page.description}</em></p>{/if}
                      <pre>{page.text || "(no text)"}</pre>
                    </details>
                  {/each}
                {/if}
              {/if}
              {#if item.step === "extract_facts" && item.facts}
                <p>
                  Partner: <strong>{item.facts.partner_name ?? "(none)"}</strong>
                  <br />Proposed file name: <code>{item.facts.filename}</code>
                  {#if item.reused}<br />Reused facts extracted for identical bytes{/if}
                </p>
                {#if item.facts.attributes.length}
                  <table class="attributes">
                    <tbody>
                      {#each item.facts.attributes as attribute (attribute.key)}
                        <tr><td><code>{attribute.key}</code></td><td>{attribute.value}</td></tr>
                      {/each}
                    </tbody>
                  </table>
                {/if}
                {#if item.facts.tags.length}
                  <p>Tags: {#each item.facts.tags as tag (tag)}<span class="tag">{tag}</span>{/each}</p>
                {/if}
                {#if item.model}<p><small>{item.model}</small></p>{/if}
              {/if}
              {#if item.step === "place_document" && item.location}
                <p>
                  Location: <strong>{locationPath(item)}</strong>
                  {#if item.location.kept}<br />Known document; location kept{/if}
                </p>
              {/if}
              {#if item.step === "create_embeddings" && item.status === "succeeded"}
                <p>
                  {item.chunk_count ?? 0} chunk(s) · {item.model}
                  {#if item.reused} · Reused chunks embedded for identical bytes{/if}
                </p>
              {/if}
              {#if item.step === "extract_content" && item.kind}
                <p>Kind: <strong>{item.kind}</strong></p>
              {/if}
              {#if item.sha256}
                <p>SHA-256: <code>{item.sha256}</code></p>
              {/if}
              {#if item.archive_path}
                <p>
                  Original: <code>{item.archive_path}</code> · {item.size_bytes} bytes
                  · {item.reused ? "Reused existing original" : "Stored new original"}
                </p>
              {/if}
              {#if item.message}
                <p class={item.status === "failed" ? "error" : ""}>
                  {#if item.error_code}<code>{item.error_code}</code>{": "}{/if}{item.message}
                </p>
              {/if}
            </li>
          {/each}
        </ol>
      {/if}
      <h3>Semantic search</h3>
      <form onsubmit={(event) => { event.preventDefault(); void runSearch(); }}>
        <input
          type="search"
          placeholder="e.g. internet contract cancellation"
          maxlength="500"
          bind:value={searchQuery}
        />
        <button type="submit" disabled={!searchQuery.trim() || searchBusy}>
          {searchBusy ? "Searching…" : "Search"}
        </button>
      </form>
      {#if searchError}<p class="error">{searchError}</p>{/if}
      {#if searchHits}
        {#if searchHits.length === 0}<p>No embedded chunks yet.</p>{/if}
        <ol class="search-hits">
          {#each searchHits as hit, index (index)}
            <li>
              <strong>{hitName(hit)}</strong> · page {hit.page} · score {hit.score.toFixed(3)}
              <pre>{hit.text.length > 400 ? `${hit.text.slice(0, 400)}…` : hit.text}</pre>
            </li>
          {/each}
        </ol>
      {/if}
    {:else if pipelineSettings}
      <p>Disabled. Start the development Compose configuration to enable the tester.</p>
    {:else if !pipelineError}
      <p>Loading pipeline settings…</p>
    {/if}
  </section>

  <section>
    <h2>Jobs</h2>
    {#if jobsError}
      <p class="error" role="alert">Could not load jobs: {jobsError}</p>
    {:else if !jobsLoaded}
      <p>Loading jobs…</p>
    {:else if jobs.length === 0}
      <p>No jobs yet.</p>
    {:else}
      <ul class="jobs">
        {#each jobs as job (job.id)}
          <li>
            <details>
              <summary>
                <strong>{job.status}</strong> · {job.kind} · attempt {job.attempts}/{job.max_attempts}
                · {new Date(job.created_at).toLocaleString()}
              </summary>
              {#if job.last_error}<p class="error">{job.last_error}</p>{/if}
              <pre>{JSON.stringify(job, null, 2)}</pre>
            </details>
          </li>
        {/each}
      </ul>
    {/if}
    <nav aria-label="Job pages">
      <button onclick={() => changePage(Math.max(0, offset - pageSize))} disabled={offset === 0}>Previous</button>
      <span>Page {Math.floor(offset / pageSize) + 1}</span>
      <button onclick={() => changePage(offset + pageSize)} disabled={!hasMore || !jobsLoaded || !!jobsError}>Next</button>
    </nav>
  </section>
</main>

<style>
  :global(body) { margin: 0; font-family: system-ui, sans-serif; color: #20252b; background: #f5f6f7; }
  main { max-width: 1000px; margin: auto; padding: 1.5rem; }
  header, nav { display: flex; align-items: center; gap: 1rem; }
  header { justify-content: space-between; }
  section { margin-top: 2rem; }
  button { padding: .4rem .8rem; cursor: pointer; }
  button:disabled { cursor: default; }
  .jobs { list-style: none; padding: 0; }
  .jobs li { background: white; border: 1px solid #dfe3e6; border-radius: .4rem; padding: 1rem; margin-bottom: .75rem; }
  summary { cursor: pointer; }
  pre { overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font-size: .85rem; }
  .error { color: #a12525; }
  form { display: flex; align-items: center; gap: .75rem; flex-wrap: wrap; }
  label { display: grid; gap: .5rem; }
  .pipeline-steps { padding-left: 1.5rem; }
  .pipeline-steps li { display: list-item; padding: .5rem 0; overflow-wrap: anywhere; }
  .pipeline-steps span { margin: 0 .75rem; }
  .settings { display: flex; flex-wrap: wrap; align-items: end; gap: .75rem; }
  .profile { margin: .75rem 0; }
  .attributes { border-collapse: collapse; font-size: .9rem; }
  .attributes td { padding: .1rem .75rem .1rem 0; vertical-align: top; }
  .tag { display: inline-block; background: #e4e9ee; border-radius: .3rem; padding: 0 .4rem; margin-right: .3rem; }
  textarea { width: 100%; font-family: ui-monospace, monospace; font-size: .85rem; }
  img { width: 100%; max-height: 240px; object-fit: contain; }
</style>
