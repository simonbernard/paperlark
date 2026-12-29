// Uploads: files this browser is still sending, and uploads the server is still processing
// (from any device), until each lands in the library.
import { REQUEST, message, request, send, type Library } from "../api";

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
  detail?: string;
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

const STEP_LABELS: Record<string, string> = {
  identify_and_validate: "Checking the file",
  hash_and_store_original: "Storing the original",
  extract_technical_data: "Reading file details",
  extract_content: "Reading the text",
  describe_photo: "Describing the photo",
  extract_facts: "Finding the facts",
  extract_photo_facts: "Finding the facts",
  register_document: "Naming and placing it",
  register_photo: "Placing it",
  match_folders: "Choosing folders",
  create_embeddings: "Preparing it for search",
};

export function stepLabel(step: string): string {
  return STEP_LABELS[step] ?? step.split("_").join(" ");
}

/** What the upload is doing now, or why it failed. */
export function uploadStatus(upload: Upload): string {
  const failed = upload.steps.find((step) => step.status === "failed");
  if (upload.state === "failed" || failed) return failed?.message ?? "Processing failed.";
  if (upload.state === "received") return "Waiting to be processed…";
  const next = upload.steps.find((step) => step.status === "pending");
  return next ? `${stepLabel(next.step)}…` : "Finishing…";
}

// The server dates photos by the client's local wall-clock time, like EXIF.
function localTime(milliseconds: number): string {
  const date = new Date(milliseconds);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

function failure(caught: unknown): string {
  const text = message(caught);
  if (text.startsWith("HTTP 413")) return "The file is larger than the upload limit.";
  if (text.startsWith("HTTP 404")) return "The folder no longer exists.";
  return text.replace(/^HTTP \d+: /, "");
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
        headers: { ...REQUEST, "Content-Type": file.type || "application/octet-stream" },
        body: file,
      });
      this.transfers = this.transfers.filter((item) => item.key !== key);
      if (!this.unfinished.some((item) => item.upload_id === created.upload_id)) this.unfinished.push(created);
      this.#soon();
    } catch (caught) {
      const item = this.transfers.find((entry) => entry.key === key);
      if (item) Object.assign(item, { status: "failed", detail: failure(caught) });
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
