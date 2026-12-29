// Requests against the Paperlark API and the shapes it returns.

export const REQUEST = { "X-Paperlark-Request": "1" };
export type Library = "documents" | "photos";

export type Folder = {
  id: string;
  library: Library;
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
  /** False while the pipeline of the library it was moved to analyzes it. */
  analyzed: boolean;
  deleted_at: string | null;
  content: {
    sha256: string;
    size_bytes: number;
    format: string;
    mime_type: string;
    preview_path: string | null;
    partner_name: string | null;
  };
  memberships: Membership[];
  /** What Paperlark read from the document, the most telling first. */
  facts: Fact[];
  tags: string[];
  created_at: string;
  /** Folders Paperlark suggests while nobody has decided where the document belongs. */
  suggestions: Suggestion[];
};

export type PageText = {
  page: number;
  text: string;
  /** For images: what the vision model saw. */
  description: string | null;
  source: "text_layer" | "vision" | "plain" | "html";
};

export type Fact = {
  key: string;
  value: string;
  value_type: "text" | "date" | "number";
  labels: { de: string; en: string };
};

/** One condition of a search plan; every one must hold. */
export type SearchFilter =
  | { kind: "text"; key: string; value: string }
  | { kind: "date_attribute"; key: string; min: string | null; max: string | null }
  | { kind: "number"; key: string; min: string | null; max: string | null }
  | { kind: "document_type"; values: string[] }
  | { kind: "tag"; value: string }
  | { kind: "folder"; folder_id: string; path: string }
  | { kind: "library"; value: Library }
  | { kind: "date"; min: string | null; max: string | null };

/** What the server read the query as; sent back edited with mode "plan". */
export type SearchPlan = {
  filters: SearchFilter[];
  /** Offered to narrow the results, not applied. */
  suggested: SearchFilter[];
  text: string;
  exact: string[];
  semantic: string;
  sort: "relevance" | "newest" | "oldest";
};

export type SearchPassage = {
  text: string;
  /** [start, end) character ranges of `text` that matched. */
  highlights: [number, number][];
};

export type SearchResult = {
  id: string;
  filename: string;
  folders: { id: string; path: string }[];
  /** The best matching page, else the text closest in meaning; none for a document found by name. */
  passage: SearchPassage | null;
};

export type SearchResponse = {
  plan: SearchPlan;
  interpreted_by: "rules" | "model" | "client";
  /** Mode "rules" only: the model would read the query; ask again with mode "auto". */
  refine: boolean;
  /** Conditions the model proposed that named nothing known, or nothing the query mentions. */
  dropped: string[];
  notices: ("planner_failed" | "embedding_failed")[];
  /** Suggested filters that would narrow these results, with how many results each keeps. */
  suggestions: { filter: SearchFilter; count: number }[];
  results: SearchResult[];
  total: number;
  next_offset: number | null;
};

export async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok) {
    let detail: unknown = await response.text();
    try { detail = JSON.parse(detail as string).detail ?? detail; } catch { /* plain text */ }
    const text = typeof detail === "string" ? detail : JSON.stringify(detail);
    throw new Error(`HTTP ${response.status}: ${text}`);
  }
  if (response.status === 204) return undefined as T;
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
