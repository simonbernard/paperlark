// Uploads: files this browser is still sending, and uploads the server is still processing
// (from any device), until each lands in the library.
import { m } from "../../paraglide/messages";
import { CSRF_HEADER, message, request, send, type Library } from "../api";
import { errorText } from "../errors";

/** Where dropped files go; built from what the user is looking at. */
export type UploadTarget = {
  library: Library;
  /** An existing folder path; the upload keeps its name there. */
  folder?: string;
  /** Documents only: Paperlark names and files them. */
  inbox?: boolean;
  /** Shown to the user, e.g. "Inbox" or "Wohnung". */
  label: string;
};

/** A file still on its way to the server. */
export type Transfer = {
  key: number;
  name: string;
  target: string;
  status: "sending" | "failed";
  /** Why it failed; turned into text when shown, so it follows the interface language. */
  error?: unknown;
};

export type UploadStep = {
  step: string;
  status: "succeeded" | "skipped" | "pending" | "failed";
  message?: string;
  error_code?: string;
};

/** An upload as the server describes it. */
export type Upload = {
  upload_id: string;
  library: Library;
  folder_path: string | null;
  inbox: boolean;
  target_document_id: string | null;
  document_id: string | null;
  created_at: string;
  original_filename: string;
  size_bytes: number;
  state: "received" | "processing" | "filed" | "failed";
  steps: UploadStep[];
};

const STEP_LABELS: Record<string, () => string> = {
  identify_and_validate: m.uploads_step_identify_and_validate,
  hash_and_store_original: m.uploads_step_hash_and_store_original,
  extract_technical_data: m.uploads_step_extract_technical_data,
  extract_content: m.uploads_step_extract_content,
  describe_photo: m.uploads_step_describe_photo,
  extract_facts: m.uploads_step_extract_facts,
  extract_photo_facts: m.uploads_step_extract_facts,
  register_document: m.uploads_step_register_document,
  register_photo: m.uploads_step_register_photo,
  match_folders: m.uploads_step_match_folders,
  create_embeddings: m.uploads_step_create_embeddings,
};

export function stepLabel(step: string): string {
  return STEP_LABELS[step]?.() ?? step.split("_").join(" ");
}

/** What the upload is doing now, or why it failed. */
export function uploadStatus(upload: Upload): string {
  const failed = upload.steps.find((step) => step.status === "failed");
  if (upload.state === "failed" || failed) return errorText(failed ? failed.error_code : "step_failed");
  if (upload.state === "received") return m.uploads_status_waiting();
  const next = upload.steps.find((step) => step.status === "pending");
  return next ? m.uploads_status_step({ step: stepLabel(next.step) }) : m.uploads_status_finishing();
}

// The server dates photos by the client's local wall-clock time, like EXIF.
function localTime(milliseconds: number): string {
  const date = new Date(milliseconds);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

const BUSY_MS = 3000;
const IDLE_MS = 15000;

class Uploads {
  transfers = $state<Transfer[]>([]);
  unfinished = $state<Upload[]>([]);
  /** Bumped whenever an upload leaves the unfinished list, so lists showing documents reload. */
  settled = $state(0);
  #nextKey = 0;
  #timer: ReturnType<typeof setTimeout> | undefined;
  #running = false;

  get sending(): number {
    return this.transfers.filter((item) => item.status === "sending").length;
  }

  get busy(): boolean {
    return this.sending > 0 || this.unfinished.some((item) => item.state !== "failed");
  }

  /** Lets the user choose files with the system dialog, then uploads them like a drop. */
  pick(target: UploadTarget) {
    const input = document.createElement("input");
    input.type = "file";
    input.multiple = true;
    if (target.library === "photos") input.accept = "image/*";
    input.addEventListener("change", () => {
      const files = [...(input.files ?? [])];
      if (files.length) this.add(files, target);
    });
    input.click();
  }

  add(files: File[], target: UploadTarget) {
    for (const file of files) {
      const key = this.#nextKey++;
      this.transfers.push({ key, name: file.name, target: target.label, status: "sending" });
      void this.#send(key, file, target);
    }
  }

  /** Forgets transfers that failed; those still sending stay. */
  clearFailed() {
    this.transfers = this.transfers.filter((item) => item.status === "sending");
  }

  /** Uploads waiting for a place: the inbox, the root (folderPath null), or a folder. */
  bound(place: "inbox" | "root" | { folderPath: string }): Upload[] {
    return this.unfinished.filter((item) => {
      if (item.library !== "documents" || item.target_document_id) return false;
      if (place === "inbox") return item.inbox;
      if (place === "root") return !item.inbox && !item.folder_path;
      return !item.inbox && item.folder_path?.toLowerCase() === place.folderPath.toLowerCase();
    });
  }

  /** A new version of the document being processed, e.g. one saved on a synced computer. */
  versionOf(documentId: string): Upload | undefined {
    return this.unfinished.find((item) => item.target_document_id === documentId);
  }

  /** Photos still processed for all photos (null) or for a photo folder and its subfolders. */
  photos(folderPath: string | null): Upload[] {
    const wanted = folderPath?.toLowerCase();
    return this.unfinished.filter((item) => {
      if (item.library !== "photos" || item.target_document_id) return false;
      if (wanted === undefined) return true;
      const path = item.folder_path?.toLowerCase();
      return path === wanted || !!path?.startsWith(wanted + "/");
    });
  }

  async refresh() {
    try {
      const listed = await request<Upload[]>("/api/uploads");
      const ids = new Set(listed.map((item) => item.upload_id));
      if (this.unfinished.some((item) => !ids.has(item.upload_id))) this.settled += 1;
      this.unfinished = listed;
    } catch {
      // The next round tries again.
    }
  }

  /** Hides a failed upload everywhere; it leaves the lists right away. */
  async dismiss(uploadId: string) {
    await send<void>(`/api/uploads/${uploadId}/dismiss`, "POST");
    this.unfinished = this.unfinished.filter((item) => item.upload_id !== uploadId);
  }

  /** Keeps the list current: often while something is processed, rarely otherwise. */
  start(): () => void {
    this.#running = true;
    void this.#tick();
    return () => {
      this.#running = false;
      clearTimeout(this.#timer);
    };
  }

  #tick = async () => {
    await this.refresh();
    if (this.#running) this.#timer = setTimeout(this.#tick, this.busy ? BUSY_MS : IDLE_MS);
  };

  async #send(key: number, file: File, target: UploadTarget) {
    const params = new URLSearchParams({ filename: file.name, library: target.library, modified_at: localTime(file.lastModified) });
    if (target.inbox) params.set("inbox", "true");
    if (target.folder) params.set("folder", target.folder);
    try {
      const created = await request<Upload>(`/api/uploads?${params}`, {
        method: "POST",
        headers: { ...CSRF_HEADER, "Content-Type": file.type || "application/octet-stream" },
        body: file,
      });
      this.transfers = this.transfers.filter((item) => item.key !== key);
      if (!this.unfinished.some((item) => item.upload_id === created.upload_id)) this.unfinished.push(created);
      this.#soon();
    } catch (caught) {
      const item = this.transfers.find((entry) => entry.key === key);
      if (item) Object.assign(item, { status: "failed", error: caught });
    }
  }

  // A new upload makes the next refresh due sooner than an idle round would.
  #soon() {
    if (!this.#running) return;
    clearTimeout(this.#timer);
    this.#timer = setTimeout(this.#tick, BUSY_MS);
  }
}

export const uploads = new Uploads();
