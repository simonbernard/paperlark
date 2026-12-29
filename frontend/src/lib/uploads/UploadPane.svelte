<script lang="ts">
  import CircleAlert from "@lucide/svelte/icons/circle-alert";
  import CircleCheck from "@lucide/svelte/icons/circle-check";
  import CircleDashed from "@lucide/svelte/icons/circle-dashed";
  import EyeOff from "@lucide/svelte/icons/eye-off";
  import LoaderCircle from "@lucide/svelte/icons/loader-circle";
  import { bytes, message, request } from "../api";
  import { PHOTOS_ROOT_NAME, ROOT_NAME } from "../shell/navigation";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Pane from "../ui/Pane.svelte";
  import { stepLabel, uploads, uploadStatus, type Upload, type UploadStep } from "./uploads.svelte";

  type Props = {
    id: string;
    onClose: () => void;
    /** It became a document; the pane can hand over to the document's details. */
    onFiled: (documentId: string) => void;
  };

  let { id, onClose, onFiled }: Props = $props();

  const POLL_MS = 2000;

  let upload = $state<Upload | null>(null);
  let error = $state("");

  // Follows this one upload closely, until it is filed or has failed.
  $effect(() => {
    const uploadId = id;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let current = true;
    upload = null;
    error = "";
    const poll = async () => {
      try {
        const loaded = await request<Upload>(`/api/uploads/${uploadId}`);
        if (!current) return;
        upload = loaded;
        if (loaded.state === "filed" && loaded.document_id) return onFiled(loaded.document_id);
        if (loaded.state !== "failed") timer = setTimeout(poll, POLL_MS);
      } catch (caught) {
        if (current) error = message(caught);
      }
    };
    void poll();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  });

  const destination = $derived.by(() => {
    if (!upload) return "";
    if (upload.inbox) return "Inbox, where Paperlark names and files it";
    const root = upload.library === "photos" ? PHOTOS_ROOT_NAME : ROOT_NAME;
    if (upload.folder_path) return [root, ...upload.folder_path.split("/")].join(" / ");
    return upload.library === "photos" ? "The folder of the month it was taken" : `${root}, in no folder`;
  });
  // The step running now: the first one not done yet, while the upload is processed.
  const running = $derived(
    upload && upload.state !== "failed" ? upload.steps.find((step) => step.status === "pending")?.step : undefined,
  );

  function stepState(step: UploadStep): "done" | "running" | "failed" | "waiting" {
    if (step.status === "succeeded" || step.status === "skipped") return "done";
    if (step.status === "failed") return "failed";
    return step.step === running ? "running" : "waiting";
  }

  let dismissing = $state(false);

  async function dismiss() {
    dismissing = true;
    error = "";
    try {
      await uploads.dismiss(id);
      onClose();
    } catch (caught) {
      error = message(caught);
    } finally {
      dismissing = false;
    }
  }

  function time(value: string): string {
    return new Date(value).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  }
</script>

<Pane title={upload?.original_filename ?? "Loading…"} label="Upload" {onClose}>
  {#if error}<Alert>{error}</Alert>{/if}

  {#if upload}
    <p class={["summary", { failed: upload.state === "failed" }]} aria-live="polite">{uploadStatus(upload)}</p>

    {#if upload.state === "failed"}
      <!-- The file is not in the archive; it stays listed until the user has seen that. -->
      <div class="actions">
        <Button variant="secondary" disabled={dismissing} onclick={dismiss}>
          <span class="with-icon"><EyeOff size={16} aria-hidden="true" /> Dismiss</span>
        </Button>
      </div>
    {/if}

    <section class="section">
      <h3 class="heading">Goes to</h3>
      <p class="value">{destination}</p>
    </section>

    <section class="section">
      <h3 class="heading">Steps</h3>
      <ol class="steps">
        {#each upload.steps as step (step.step)}
          <li class={["step", stepState(step)]}>
            <span class="icon">
              {#if stepState(step) === "done"}<CircleCheck size={18} aria-hidden="true" />
              {:else if stepState(step) === "running"}<LoaderCircle class="spin" size={18} aria-hidden="true" />
              {:else if stepState(step) === "failed"}<CircleAlert size={18} aria-hidden="true" />
              {:else}<CircleDashed size={18} aria-hidden="true" />{/if}
            </span>
            <span class="text">
              <span class="label">{stepLabel(step.step)}<span class="sr-only"> ({stepState(step)})</span></span>
              {#if stepState(step) === "failed" && step.message}<span class="reason">{step.message}</span>{/if}
            </span>
          </li>
        {/each}
      </ol>
    </section>

    <section class="section">
      <h3 class="heading">File</h3>
      <p class="value muted">{bytes(upload.size_bytes)} · uploaded {time(upload.created_at)}</p>
    </section>
  {/if}
</Pane>

<style>
  .actions { display: flex; flex-wrap: wrap; gap: .5rem; }
  .with-icon { display: inline-flex; align-items: center; gap: .5rem; }
  .summary { margin: 0; padding: .75rem .9rem; border-radius: var(--radius-sm); background: var(--color-background); font-size: var(--type-small); }
  .summary.failed { background: var(--color-error-soft); color: var(--color-error); }
  .section { display: grid; gap: .5rem; }
  .heading {
    margin: 0;
    color: var(--color-muted);
    font-size: var(--type-caption);
    font-weight: 700;
    letter-spacing: .14em;
    text-transform: uppercase;
  }
  .value { margin: 0; font-size: var(--type-small); }
  .muted { color: var(--color-muted); }
  .steps { display: grid; gap: .55rem; margin: 0; padding: 0; list-style: none; }
  .step { display: flex; align-items: flex-start; gap: .65rem; font-size: var(--type-small); }
  .icon { display: grid; flex: none; color: var(--color-line-strong); }
  .done .icon { color: var(--color-accent); }
  .running .icon { color: var(--color-ink); }
  .failed .icon, .failed .reason { color: var(--color-error); }
  .waiting .label { color: var(--color-muted); }
  .text { display: grid; gap: .15rem; }
  .reason { font-size: var(--type-caption); line-height: 1.4; }
  .icon :global(.spin) { animation: spin 1s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .icon :global(.spin) { animation: none; } }
</style>
