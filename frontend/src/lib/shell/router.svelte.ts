// The URL reflects the view and its open pane, so reloading, sharing a link, and the
// browser's back and forward buttons work: /, /inbox, /trash, /settings, /settings/workspace, /search?q=…,
// /archive and /archive/<folder path>, /photos, /photos/trash and /photos/folders/<folder path>,
// each place searched within with ?q=, with the pane as ?document=, ?photo=, ?upload=,
// ?panel=folder or ?new-folder=<path>.
import { folders, photoFolders, type Folders } from "../folders/folders.svelte";
import type { Pane, View } from "./navigation";

const FIXED: Record<string, View> = {
  "/": { kind: "home" },
  "/inbox": { kind: "inbox" },
  "/trash": { kind: "trash" },
  "/photos": { kind: "photos" },
  "/photos/trash": { kind: "photo-trash" },
  "/settings": { kind: "account" },
  "/settings/workspace": { kind: "workspace" },
  "/archive": { kind: "root" },
};

// Where each library's folder URLs start.
const FOLDER_PREFIX = { documents: "/archive/", photos: "/photos/folders/" } as const;
type FolderLibrary = keyof typeof FOLDER_PREFIX;
const STORES: Record<FolderLibrary, Folders> = { documents: folders, photos: photoFolders };

function segments(path: string): string[] {
  return path.split("/").filter(Boolean).map((segment) => decodeURIComponent(segment));
}

function folderPath(store: Folders, id: string, prefix: string): string | null {
  const folder = store.byId(id);
  return folder ? prefix + folder.path.split("/").map(encodeURIComponent).join("/") : null;
}

function href(view: View, pane: Pane | null): string | null {
  let path: string | null;
  if (view.kind === "folder") {
    path = folderPath(folders, view.id, FOLDER_PREFIX.documents);
  } else if (view.kind === "photo-folder") {
    path = folderPath(photoFolders, view.id, FOLDER_PREFIX.photos);
  } else if (view.kind === "missing") {
    path = null;
  } else if (view.kind === "search") {
    path = "/search";
  } else {
    path = Object.keys(FIXED).find((key) => FIXED[key].kind === view.kind) ?? "/";
  }
  if (path === null) return null;
  const query = new URLSearchParams();
  if ("q" in view && view.q) query.set("q", view.q);
  if (pane?.kind === "document" || pane?.kind === "photo" || pane?.kind === "upload") query.set(pane.kind, pane.id);
  else if (pane?.kind === "folder") query.set("panel", "folder");
  else if (pane?.kind === "new-folder") query.set("new-folder", pane.path);
  const search = query.toString();
  return search ? `${path}?${search}` : path;
}

function paneFrom(query: URLSearchParams): Pane | null {
  for (const kind of ["document", "photo", "upload"] as const) {
    const id = query.get(kind);
    if (id) return { kind, id };
  }
  if (query.get("panel") === "folder") return { kind: "folder" };
  const suggested = query.get("new-folder");
  return suggested ? { kind: "new-folder", path: suggested } : null;
}

class Router {
  view = $state<View>({ kind: "home" });
  pane = $state<Pane | null>(null);
  // A folder path from the URL, waiting for its library's folder list to resolve it, and its search.
  #pending: { library: FolderLibrary; path: string[] } | null = null;
  #pendingQuery: string | undefined;

  /** Reads the current URL, and follows back and forward from then on. */
  start(): () => void {
    this.#read();
    const onPop = () => this.#read();
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }

  /** Opens a view; the pane closes unless one is given. */
  go(view: View, pane: Pane | null = null) {
    this.view = view;
    this.pane = pane;
    this.#write(false);
  }

  /** Opens or closes the pane. `replace` keeps stepping through a list out of the history. */
  show(pane: Pane | null, replace = false) {
    this.pane = pane;
    this.#write(replace);
  }

  /** Resolves a folder URL once folders are loaded, and keeps the URL in step with renames. */
  sync() {
    if (this.#pending) {
      const { library, path } = this.#pending;
      const store = STORES[library];
      if (!store.loaded) return;
      const wanted = path.join("/").toLowerCase();
      const folder = store.all.find((item) => item.path.toLowerCase() === wanted);
      this.#pending = null;
      const kind = library === "photos" ? "photo-folder" : "folder";
      this.view = folder ? { kind, id: folder.id, q: this.#pendingQuery } : { kind: "missing" };
    }
    if (!folders.loaded || !photoFolders.loaded) return;
    this.#write(true);
  }

  #read() {
    const { pathname, search } = window.location;
    const path = pathname.replace(/\/+$/, "") || "/";
    const query = new URLSearchParams(search);
    this.pane = paneFrom(query);
    const q = query.get("q") || undefined;
    this.#pending = null;
    const library = (Object.keys(FOLDER_PREFIX) as FolderLibrary[]).find((key) => path.startsWith(FOLDER_PREFIX[key]));
    if (path === "/search") {
      this.view = { kind: "search", q: q ?? "" };
    } else if (FIXED[path]) {
      const view = FIXED[path];
      this.view = view.kind === "home" || view.kind === "account" || view.kind === "workspace" ? view : { ...view, q } as View;
    } else if (library) {
      this.#pending = { library, path: segments(path.slice(FOLDER_PREFIX[library].length)) };
      this.#pendingQuery = q;
      this.sync();
    } else {
      this.view = { kind: "missing" };
    }
  }

  #write(replace: boolean) {
    if (this.#pending) return;
    const next = href(this.view, this.pane);
    if (next === null || next === window.location.pathname + window.location.search) return;
    if (replace) history.replaceState(null, "", next);
    else history.pushState(null, "", next);
  }
}

export const router = new Router();
