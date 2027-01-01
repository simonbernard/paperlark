// The sync status of both libraries, shared by the navigation, Status, and Needs you, and what
// needs the user, with a system notification when something new does (SYNC.md, section 10).

import { listen } from "@tauri-apps/api/event";
import { isPermissionGranted, requestPermission, sendNotification } from "@tauri-apps/plugin-notification";
import type { Library } from "$frontend/lib/api";
import { m } from "$frontend/paraglide/messages";
import { loadSyncStatus, message, type SyncStatus } from "./core";

/** failed: a change the server refused, tried again every round; in_the_way: a file Paperlark
 * doesn't know holds the place of a server change; refused: an upload or move the server
 * refused, sent again once the file changes. */
export type AttentionKind = "failed" | "in_the_way" | "refused";

export type Attention = {
  library: Library;
  kind: AttentionKind;
  /** Relative to the sync folder; empty if it has no file. */
  path: string;
  code: string;
  /** For a refused move: the document the file is. */
  document?: string;
};

const LIBRARIES: Library[] = ["documents", "photos"];
/** What was notified already, kept across restarts so a start doesn't repeat it. */
const NOTIFIED = "paperlark.notified";

function attentionOf(status: SyncStatus | null): Attention[] {
  const items: Attention[] = [];
  for (const library of LIBRARIES) {
    const item = status?.[library];
    if (item?.state !== "synced") continue;
    for (const problem of item.failed) items.push({ library, kind: "failed", ...problem });
    for (const path of item.skipped) items.push({ library, kind: "in_the_way", path, code: "" });
    for (const problem of item.rejected) items.push({ library, kind: "refused", ...problem });
  }
  return items;
}

function key(item: Attention): string {
  return [item.library, item.kind, item.path, item.code].join("\u0000");
}

class Sync {
  status = $state<SyncStatus | null>(null);
  error = $state("");
  readonly attention = $derived(attentionOf(this.status));
  /** The libraries whose every document is gone, waiting for the user's answer. */
  readonly questions = $derived(LIBRARIES.filter((library) => {
    const item = this.status?.[library];
    return item?.state === "synced" && item.question;
  }));
  /** For the badge: files, and questions. */
  readonly count = $derived(this.attention.length + this.questions.length);
  #started = false;

  start() {
    if (this.#started) return;
    this.#started = true;
    loadSyncStatus().then((loaded) => this.#update(loaded)).catch((caught) => (this.error = message(caught)));
    void listen<SyncStatus>("sync-status", (event) => this.#update(event.payload));
  }

  #update(status: SyncStatus) {
    this.status = status;
    this.error = "";
    void this.#notify();
  }

  /** One notification for everything that needs the user and didn't before; what no longer
   * does is forgotten, so it is told again if it comes back. */
  async #notify() {
    const current = [...attentionOf(this.status).map(key), ...this.questions.map((library) => `question\u0000${library}`)];
    let notified: string[] = [];
    try {
      notified = JSON.parse(localStorage.getItem(NOTIFIED) ?? "[]");
    } catch { /* Starts over. */ }
    const fresh = current.filter((item) => !notified.includes(item));
    localStorage.setItem(NOTIFIED, JSON.stringify(current));
    if (!fresh.length) return;
    let allowed = await isPermissionGranted();
    if (!allowed) allowed = (await requestPermission()) === "granted";
    if (allowed) sendNotification({ title: "Paperlark", body: m.desktop_sync_attention({ count: fresh.length }) });
  }
}

export const sync = new Sync();
