<script lang="ts">
  import CircleAlert from "@lucide/svelte/icons/circle-alert";
  import CircleCheck from "@lucide/svelte/icons/circle-check";
  import CircleDashed from "@lucide/svelte/icons/circle-dashed";
  import EyeOff from "@lucide/svelte/icons/eye-off";
  import { m } from "../../paraglide/messages";
  import { message, request } from "../api";
  import { errorText } from "../errors";
  import { formatBytes, formatDateTime } from "../format";
  import { photosRootName, rootName } from "../shell/navigation";
  import Alert from "../ui/Alert.svelte";
  import Button from "../ui/Button.svelte";
  import Note from "../ui/Note.svelte";
  import Pane from "../ui/Pane.svelte";
  import Section from "../ui/Section.svelte";
  import Spinner from "../ui/Spinner.svelte";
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
    // Photos through the inbox go into the folder of the month they were taken.
    if (upload.inbox) return upload.library === "photos" ? m.uploads_pane_destination_month() : m.uploads_pane_destination_inbox();
    const root = upload.library === "photos" ? photosRootName() : rootName();
    if (upload.folder_path) return [root, ...upload.folder_path.split("/")].join(" / ");
    return m.uploads_pane_destination_root({ root });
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

  const STATE_LABELS = {
    done: m.uploads_pane_step_done,
    running: m.uploads_pane_step_running,
    failed: m.uploads_pane_step_failed,
    waiting: m.uploads_pane_step_waiting,
  };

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
</script>

<Pane title={upload?.original_filename ?? m.common_loading()} label={m.uploads_pane_label()} {onClose}>
  {#if error}<Alert>{error}</Alert>{/if}

  {#if upload}
    <p class={["summary", { failed: upload.state === "failed" }]} aria-live="polite">{uploadStatus(upload)}</p>

    {#if upload.state === "failed"}
      <!-- The file is not in the archive; it stays listed until the user has seen that. -->
      <div class="actions">
        <Button variant="secondary" icon={EyeOff} disabled={dismissing} onclick={dismiss}>{m.common_dismiss()}</Button>
      </div>
    {/if}

    <Section heading={m.uploads_pane_goes_to()}>
      <p class="value">{destination}</p>
    </Section>

    <Section heading={m.uploads_pane_steps()}>
      <ol class="steps">
        {#each upload.steps as step (step.step)}
          <li class={["step", stepState(step)]}>
            <span class="icon">
              {#if stepState(step) === "done"}<CircleCheck size={18} aria-hidden="true" />
              {:else if stepState(step) === "running"}<Spinner />
              {:else if stepState(step) === "failed"}<CircleAlert size={18} aria-hidden="true" />
              {:else}<CircleDashed size={18} aria-hidden="true" />{/if}
            </span>
            <span class="text">
              <span class="label">{stepLabel(step.step)}<span class="sr-only"> ({STATE_LABELS[stepState(step)]()})</span></span>
              {#if stepState(step) === "failed"}<span class="reason">{errorText(step.error_code)}</span>{/if}
            </span>
          </li>
        {/each}
      </ol>
    </Section>

    <Section heading={m.uploads_pane_file()}>
      <Note>{m.uploads_pane_file_details({ size: formatBytes(upload.size_bytes), date: formatDateTime(upload.created_at, false) })}</Note>
    </Section>
  {/if}
</Pane>

<style>
  .actions { display: flex; flex-wrap: wrap; gap: .5rem; }
  .summary { margin: 0; padding: .75rem .9rem; border-radius: var(--radius-sm); background: var(--color-background); font-size: var(--type-small); }
  .summary.failed { background: var(--color-error-soft); color: var(--color-error); }
  .value { margin: 0; font-size: var(--type-small); }
  .steps { display: grid; gap: .55rem; }
  .step { display: flex; align-items: flex-start; gap: .65rem; font-size: var(--type-small); }
  .icon { display: grid; flex: none; color: var(--color-line-strong); }
  .done .icon { color: var(--color-accent); }
  .running .icon { color: var(--color-ink); }
  .failed .icon, .failed .reason { color: var(--color-error); }
  .waiting .label { color: var(--color-muted); }
  .text { display: grid; gap: .15rem; }
  .reason { font-size: var(--type-caption); line-height: 1.4; }
</style>
