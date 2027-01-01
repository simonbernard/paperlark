// The commands of the Rust core (src-tauri/src/commands.rs). The device token stays there.

import { convertFileSrc, invoke } from "@tauri-apps/api/core";
import type { DocumentDetail, Library, SearchPlan, SearchResponse } from "$frontend/lib/api";
import { errorText, unreachableText } from "$frontend/lib/errors";
import { m } from "$frontend/paraglide/messages";

export type Account = {
  /** The server's base address, ending in "/". */
  server: string;
  email: string;
  /** The library's language; null while the server cannot be reached. */
  language: string | null;
  online: boolean;
};

/** Shaped like the API's errors; `code` names what went wrong. */
type CoreError = { code: string; detail: string; params: Record<string, unknown> };

/** The library's language as last heard from the server; null before the first sign-in. */
export function savedLanguage(): Promise<string | null> {
  return invoke("saved_language");
}

/** The signed-in account, checked with the server; null if signed out or revoked there. */
export function loadAccount(): Promise<Account | null> {
  return invoke("account");
}

export function signIn(server: string, email: string, password: string): Promise<Account> {
  return invoke("sign_in", { server, email, password });
}

/** False if the server could not be told; the session then stays listed on the Account page. */
export function signOut(): Promise<boolean> {
  return invoke("sign_out");
}

const CORE_MESSAGES: Record<string, () => string> = {
  network: unreachableText,
  not_paperlark: m.desktop_error_not_paperlark,
  invalid_server_url: m.desktop_error_invalid_server_url,
  insecure_server_url: m.desktop_error_insecure_server_url,
  keychain_failed: m.desktop_error_keychain_failed,
  storage_failed: m.desktop_error_storage_failed,
  invalid_shortcut: m.desktop_error_invalid_shortcut,
  shortcut_unavailable: m.desktop_error_shortcut_unavailable,
  open_failed: m.desktop_error_open_failed,
  folder_missing: m.desktop_error_folder_missing,
  folder_not_writable: m.desktop_error_folder_not_writable,
  folder_nested: m.desktop_error_folder_nested,
  folder_on_network: m.desktop_error_folder_on_network,
  local_file_failed: m.desktop_error_local_file_failed,
  download_damaged: m.desktop_error_download_damaged,
  sync_folder_missing: m.desktop_error_sync_folder_missing,
  sync_folder_replaced: m.desktop_error_sync_folder_replaced,
  upload_refused: m.desktop_error_upload_refused,
};

/** The interface's text for a failed command. */
export function message(caught: unknown): string {
  const error = caught as Partial<CoreError> | null;
  const code = typeof error?.code === "string" ? error.code : null;
  const params = error?.params ?? {};
  if (code === "folder_in_cloud") return m.desktop_error_folder_in_cloud({ service: String(params.service ?? "") });
  if (code === "folder_not_empty") return m.desktop_error_folder_not_empty({ count: Number(params.count ?? 0) });
  const own = code ? CORE_MESSAGES[code] : undefined;
  return own ? own() : errorText(code, params);
}

/** The tray menu's texts; `search` and `browser` only while signed in. */
export function setTrayMenu(labels: {
  status: string; open: string; search: string | null; browser: string | null; quit: string;
}): Promise<void> {
  return invoke("set_tray_menu", { labels });
}

export type SearchRequest = {
  q: string;
  library: Library;
  mode: "auto" | "rules" | "plan";
  plan?: SearchPlan;
  limit: number;
  offset?: number;
};

/** `POST /api/search` through the core, which holds the token. */
export function search(body: SearchRequest): Promise<SearchResponse> {
  return invoke("search", { body });
}

/** A result's details: facts, tags, date, folders. */
export function loadDocument(id: string): Promise<DocumentDetail> {
  return invoke("document", { id });
}

/** Opens a result in the web interface, and closes the palette. */
export function openResult(id: string, library: Library): Promise<void> {
  return invoke("open_result", { id, library });
}

/** Fits the palette window to its content, keeping it centred. */
export function resizePalette(width: number, height: number): Promise<void> {
  return invoke("resize_palette", { width, height });
}

export function hidePalette(): Promise<void> {
  return invoke("hide_palette");
}

export function showWindow(): Promise<void> {
  return invoke("show_window");
}

/** A document's preview image, loaded by the core with the token. */
export function previewSrc(id: string): string {
  return convertFileSrc(id, "preview");
}

export type Shortcut = {
  /** E.g. "Alt+Space"; see shortcut.ts for how it is shown. */
  shortcut: string;
  /** False if another app holds it or the system has no global shortcuts. */
  registered: boolean;
};

export function loadShortcut(): Promise<Shortcut> {
  return invoke("shortcut");
}

/** Switches to `shortcut`; on failure the previous one stays. */
export function setShortcut(shortcut: string): Promise<Shortcut> {
  return invoke("set_shortcut", { shortcut });
}

export type SyncFolders = { documents: string | null; photos: string | null };

export function loadSyncFolders(): Promise<SyncFolders> {
  return invoke("sync_folders");
}

/** Checks the folder and makes it the library's sync folder; rejects it with a reason otherwise. */
export function setSyncFolder(library: Library, path: string): Promise<SyncFolders> {
  return invoke("set_sync_folder", { library, path });
}

/** Stops syncing the library's folder; its files stay where they are. */
export function removeSyncFolder(library: Library): Promise<SyncFolders> {
  return invoke("remove_sync_folder", { library });
}

/** A file the sync can't handle on its own: its path in the sync folder (empty if it has no
 * file), why as an error code, and for a refused move the document it is. */
export type Problem = { path: string; code: string; document?: string };

export type LibraryStatus =
  | { state: "off" }
  | { state: "ready" }
  | { state: "running"; done: number; total: number }
  /** `checked_at`: when the server was last asked for changes, in seconds since 1970. */
  | { state: "synced"; documents: number; checked_at: number; offline: boolean; skipped: string[]; failed: Problem[]; uploading: number; rejected: Problem[]; question: boolean }
  | { state: "failed"; code: string; detail: string };

export type SyncStatus = Record<Library, LibraryStatus>;

/** The user's answer when every document of a sync folder is gone: delete them on the server
 * too, or bring them back. */
export function answerDeletion(library: Library, remove: boolean): Promise<void> {
  return invoke("answer_deletion", { library, delete: remove });
}

export function loadSyncStatus(): Promise<SyncStatus> {
  return invoke("sync_status");
}

export type Happened = "uploaded" | "sent" | "moved" | "deleted" | "downloaded" | "updated" | "placed" | "removed";

/** One entry of what the sync did; `at` in seconds since 1970. */
export type ActivityEntry = { library: Library; at: number; kind: Happened; path: string; document: string | null };

/** What the sync did in both libraries, newest first. */
export function loadActivity(): Promise<ActivityEntry[]> {
  return invoke("activity");
}

/** Shows the file in Finder or Explorer; if it is gone, the folder it was in. */
export function reveal(library: Library, path: string): Promise<void> {
  return invoke("reveal", { library, path });
}

/** Moves a new file the server refused into the system's trash. */
export function trashRefused(library: Library, path: string): Promise<void> {
  return invoke("trash_refused", { library, path });
}

/** Runs a round now: everything left is tried again. */
export function syncNow(): Promise<void> {
  return invoke("sync_now");
}
