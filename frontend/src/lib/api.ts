// Requests against the Paperlark API and the shapes it returns.

export const REQUEST = { "X-Paperlark-Request": "1" };
export const LIBRARIES = { documents: "Documents", photos: "Media library" } as const;
export type Library = keyof typeof LIBRARIES;

export type Folder = {
  id: string;
  parent_id: string | null;
  name: string;
  path: string;
  description: string | null;
  document_count: number;
  /** Learned from documents the user filed by hand: [name, count] pairs. */
  profile: { partners: [string, number][]; document_types: [string, number][]; tags: [string, number][] };
};

export type Suggestion = {
  /** Null for a folder that does not exist yet. */
  folder_id: string | null;
  path: string;
  new: boolean;
  reason: string;
};

export type NewFolderGroup = {
  path: string;
  documents: { id: string; name: string; reason: string }[];
};

export type DocumentItem = {
  id: string;
  name: string;
  filename: string;
  library: Library;
  revision: number;
  inbox: boolean;
  taken_on: string | null;
  deleted_at: string | null;
  created_at: string;
  sha256: string;
  size_bytes: number;
  mime_type: string;
  preview_path: string | null;
  membership?: "manual" | "automatic";
  reason?: string | null;
  suggestions?: Suggestion[];
};

export type Membership = {
  folder_id: string;
  path: string | null;
  kind: "manual" | "automatic" | "rejected";
  filename: string;
  reason: string | null;
  trashed: boolean;
};

export type DocumentDetail = {
  id: string;
  filename: string;
  library: Library;
  revision: number;
  inbox: boolean;
  taken_on: string | null;
  /** Media library folder of a photo, e.g. "2024/2024-06". */
  path: string | null;
  library_confirmed: boolean;
  deleted_at: string | null;
  content: {
    sha256: string;
    size_bytes: number;
    format: string;
    mime_type: string;
    kind: string | null;
    preview_path: string | null;
    partner_name: string | null;
  };
  memberships: Membership[];
};

export async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok) {
    let detail: unknown = await response.text();
    try { detail = JSON.parse(detail as string).detail ?? detail; } catch { /* plain text */ }
    const text = typeof detail === "string" ? detail : JSON.stringify(detail);
    throw new Error(`HTTP ${response.status}: ${text}`);
  }
  return response.json();
}

export function send<T>(url: string, method: string, body?: unknown): Promise<T> {
  return request<T>(url, {
    method,
    headers: body === undefined ? REQUEST : { ...REQUEST, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export function message(caught: unknown): string {
  return caught instanceof Error ? caught.message : "Unknown error";
}

export function bytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KiB`;
  return `${(size / 1024 / 1024).toFixed(1)} MiB`;
}
