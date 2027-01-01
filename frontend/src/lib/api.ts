// Requests against the Paperlark API and the shapes it returns.

import { errorText, unreachableText } from "./errors";

/** Sent with every request that changes something; the server refuses those without it (CSRF). */
export const CSRF_HEADER = { "X-Paperlark-Request": "1" };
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
  /** In a folder's listing: who put it there, and why Paperlark did. */
  placed_by?: PlacedBy;
  reason?: string | null;
  suggestions?: Suggestion[];
};

/** Who put a document into its place: the user, or Paperlark sorting it from the inbox. */
export type PlacedBy = "user" | "paperlark";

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
  /** Its one place: a folder, or none for the root or the inbox. */
  folder: { id: string; path: string } | null;
  placed_by: PlacedBy;
  reason: string | null;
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

/** What a preview file shows; the server writes JPEG images and plain text (see pipeline/archive.py). */
export function previewKind(path: string | null): "image" | "text" | null {
  if (path?.endsWith(".jpg")) return "image";
  if (path?.endsWith(".txt")) return "text";
  return null;
}

/** A request the server answered with an error; `message` is the server's English explanation. */
export class ApiError extends Error {
  readonly status: number;
  /** The server's stable name for what went wrong, e.g. "folder_name_taken", when it sends one. */
  readonly code: string | null;
  /** Values for the text of `code`, e.g. `{ documents: 3 }`. */
  readonly params: Record<string, unknown>;

  constructor(status: number, detail: string, code: string | null = null, params: Record<string, unknown> = {}) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.params = params;
  }
}

/** Whether the server named the failure with this code, e.g. "folder_name_taken". */
export function failedWithCode(caught: unknown, code: string): boolean {
  return caught instanceof ApiError && caught.code === code;
}

export async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok) {
    const text = await response.text();
    let detail: unknown = text;
    let code: string | null = null;
    let params: Record<string, unknown> = {};
    try {
      const body = JSON.parse(text);
      detail = body.detail ?? text;
      code = typeof body.code === "string" ? body.code : null;
      if (body.params && typeof body.params === "object") params = body.params;
    } catch { /* plain text */ }
    const shown = typeof detail === "string" ? detail : JSON.stringify(detail);
    throw new ApiError(response.status, shown || `HTTP ${response.status}`, code, params);
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}

export function send<T>(url: string, method: string, body?: unknown): Promise<T> {
  return request<T>(url, {
    method,
    headers: body === undefined ? CSRF_HEADER : { ...CSRF_HEADER, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

/** What went wrong, for showing to the user in the interface language. */
export function message(caught: unknown): string {
  if (caught instanceof ApiError) {
    // Without a code the answer came from the proxy, e.g. while the API restarts.
    return errorText(caught.code ?? (caught.status >= 500 ? "service_unavailable" : null), caught.params);
  }
  return caught instanceof TypeError ? unreachableText() : errorText(null);
}
