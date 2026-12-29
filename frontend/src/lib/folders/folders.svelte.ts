// Each library's folders, shared by the rail, the folder views, and the dialogs.
import { message, request, send, type Folder, type Library } from "../api";
import { PHOTOS_ROOT_NAME, ROOT_NAME } from "../shell/navigation";

/** The "Inside" choice for the top level, which the API names with no parent. */
export const TOP = "top";

export type FolderChanges = { name?: string; description?: string | null; parent_id?: string | null };

export class Folders {
  all = $state<Folder[]>([]);
  loaded = $state(false);
  error = $state("");
  readonly library: Library;
  /** What the top of this tree is called, e.g. in breadcrumbs and folder choices. */
  readonly rootName: string;

  constructor(library: Library, rootName: string) {
    this.library = library;
    this.rootName = rootName;
  }

  byId(id: string): Folder | undefined {
    return this.all.find((folder) => folder.id === id);
  }

  /** Direct subfolders; null for the root's. */
  children(parentId: string | null): Folder[] {
    return this.all.filter((folder) => folder.parent_id === parentId);
  }

  /** The folder and everything below it. */
  subtree(id: string): string[] {
    return [id, ...this.children(id).flatMap((child) => this.subtree(child.id))];
  }

  /** Places a folder can go, by path; without a folder's own subtree when moving it. */
  places(moving?: string): { value: string; label: string }[] {
    const excluded = new Set(moving ? this.subtree(moving) : []);
    return [
      { value: TOP, label: `${this.rootName} (top level)` },
      ...[...this.all]
        .filter((folder) => !excluded.has(folder.id))
        .sort((a, b) => a.path.localeCompare(b.path))
        .map((folder) => ({ value: folder.id, label: `${this.rootName} / ${folder.path.split("/").join(" / ")}` })),
    ];
  }

  async load() {
    try {
      this.all = await request<Folder[]>(`/api/folders?library=${this.library}`);
      this.error = "";
    } catch (caught) {
      this.error = message(caught);
    } finally {
      this.loaded = true;
    }
  }

  async create(name: string, parentId: string | null, description: string): Promise<Folder> {
    const created = await send<Folder>("/api/folders", "POST", {
      name,
      parent_id: parentId,
      description: description || null,
      // Subfolders take their parent's library; only top-level folders name one.
      ...(parentId ? {} : { library: this.library }),
    });
    await this.load();
    return this.byId(created.id) ?? created;
  }

  async update(id: string, changes: FolderChanges): Promise<void> {
    await send<Folder>(`/api/folders/${id}`, "PATCH", changes);
    await this.load();
  }

  /** Deletes the folder and its subfolders; returns how many documents or photos went to the trash. */
  async remove(id: string): Promise<number> {
    const result = await send<{ trashed_documents: number }>(`/api/folders/${id}?confirm=true`, "DELETE");
    await this.load();
    return result.trashed_documents;
  }
}

export const folders = new Folders("documents", ROOT_NAME);
export const photoFolders = new Folders("photos", PHOTOS_ROOT_NAME);

export function folderStore(library: Library): Folders {
  return library === "photos" ? photoFolders : folders;
}
