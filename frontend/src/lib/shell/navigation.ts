import { m } from "../../paraglide/messages";

/** What the documents area shows: the search home, the inbox, the trash, the root, or a folder. */
export type Place =
  | { kind: "home" }
  // With `q`, each shows the search results within it: the inbox, the trash, the whole
  // archive, or a folder with its subfolders.
  | { kind: "inbox" | "trash"; q?: string }
  // Documents in no folder; the top of the folder tree.
  | { kind: "root"; q?: string }
  | { kind: "folder"; id: string; q?: string };

/** Search results across the documents library. */
export type SearchView = { kind: "search"; q: string };

/** What the media library shows: all photos, the trash, or a folder with its subfolders.
 *  With `q`, each shows the search results within it. */
export type PhotoPlace =
  | { kind: "photos"; q?: string }
  | { kind: "photo-trash"; q?: string }
  | { kind: "photo-folder"; id: string; q?: string };

/** Everything the main area can show; a folder whose URL matches no folder is "missing". */
export type View = Place | SearchView | PhotoPlace | { kind: "account" } | { kind: "workspace" } | { kind: "missing" };

/** An entry of a library's folder rail, whichever library it belongs to. */
export type RailPlace = { kind: "inbox" | "root" | "trash" } | { kind: "folder"; id: string };

export function isPhotoPlace(view: View): view is PhotoPlace {
  return view.kind === "photos" || view.kind === "photo-trash" || view.kind === "photo-folder";
}

/** What the right-hand slot of a place shows. */
export type Pane =
  | { kind: "document"; id: string }
  | { kind: "photo"; id: string }
  | { kind: "upload"; id: string }
  | { kind: "folder" }
  | { kind: "new-folder"; path: string };

export function samePane(a: Pane | null, b: Pane | null): boolean {
  if (!a || !b || a.kind !== b.kind) return false;
  if (a.kind === "new-folder" && b.kind === "new-folder") return a.path === b.path;
  if ("id" in a && "id" in b) return a.id === b.id;
  return true;
}

/** What the top of the documents library is called. */
export function rootName(): string {
  return m.common_archive();
}

/** What the top of the media library is called. */
export function photosRootName(): string {
  return m.common_all_photos();
}
