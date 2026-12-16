export type Doc = {
  id: string;
  filename: string;
  status: string;
  processed_pages: number;
  total_pages: number;
  index_status: string;
  error: string | null;
  created_at: string;
};
export type Invoice = {
  id: string;
  version: number;
  corrected: boolean;
  data: Record<string, unknown>;
  issues: { code: string; field: string; message: string; severity: string }[];
};
export type Detail = {
  document: Doc;
  invoices: Invoice[];
  pages: {
    number: number;
    source: string;
    text: string;
    sheet?: string;
    error?: string;
  }[];
  history: {
    kind: string;
    created_at: string;
    details: Record<string, unknown>;
  }[];
};
export function key() {
  return sessionStorage.getItem("workspace-key") || "";
}
export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: {
      "X-API-Key": key(),
      ...(options.body instanceof FormData
        ? {}
        : { "Content-Type": "application/json" }),
      ...options.headers,
    },
  });
  if (!response.ok) {
    const body = await response
      .json()
      .catch(() => ({ detail: response.statusText }));
    throw new Error(
      typeof body.detail === "string"
        ? body.detail
        : JSON.stringify(body.detail),
    );
  }
  return response.json();
}
export async function download(doc: Doc) {
  const response = await fetch(`/api/documents/${doc.id}/file`, {
    headers: { "X-API-Key": key() },
  });
  if (!response.ok) throw new Error("Could not download source document");
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = doc.filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
