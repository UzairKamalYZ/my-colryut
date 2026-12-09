import type {
  Advice,
  Basket,
  CrawlerStatus,
  MappingAction,
  MappingCandidate,
  MappingReviewItem,
  Ok,
  ProductDetail,
  ProductRow,
  ReceiptDetail,
  ReceiptRow,
  Summary,
  UploadResult,
} from "./types";

/**
 * Typed client for the colruyt-intel API.
 *
 * - Every URL is relative (`api/...`, no leading slash) so the SPA keeps working when
 *   it is served under a sub-path. The router uses hash history for the same reason:
 *   the document URL never changes, so relative URLs always resolve against the app root.
 * - Every POST sends `X-Requested-With: colruyt-intel` (the server answers 403 without it).
 */

export const CSRF_HEADER = "X-Requested-With";
export const CSRF_VALUE = "colruyt-intel";

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

let fetchImpl: FetchLike = (input, init) => globalThis.fetch(input, init);

/** Swap the transport (the mock layer and tests use this). */
export function setFetchImpl(impl: FetchLike): void {
  fetchImpl = impl;
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(`${status}: ${detail}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function readError(res: Response): Promise<ApiError> {
  let detail = res.statusText || "Request failed";
  try {
    const body: unknown = await res.json();
    if (body && typeof body === "object" && "detail" in body) {
      const d = (body as { detail: unknown }).detail;
      detail = typeof d === "string" ? d : JSON.stringify(d);
    }
  } catch {
    // Not JSON: keep the status text.
  }
  return new ApiError(res.status, detail);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetchImpl(path, init);
  if (!res.ok) throw await readError(res);
  return (await res.json()) as T;
}

function get<T>(path: string): Promise<T> {
  return request<T>(path, { headers: { Accept: "application/json" } });
}

function post<T>(path: string, body?: BodyInit | object): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json", [CSRF_HEADER]: CSRF_VALUE };
  let payload: BodyInit | undefined;
  if (body instanceof FormData) {
    payload = body; // the browser sets the multipart boundary
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  return request<T>(path, { method: "POST", headers, body: payload });
}

function query(params: Record<string, string | undefined>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) qs.set(k, v);
  const s = qs.toString();
  return s ? `?${s}` : "";
}

export const api = {
  summary: () => get<Summary>("api/summary"),
  basket: () => get<Basket>("api/basket"),
  advice: () => get<Advice[]>("api/advice"),
  products: (params: { q?: string; cadence?: string } = {}) =>
    get<ProductRow[]>(`api/products${query(params)}`),
  product: (id: number) => get<ProductDetail>(`api/products/${id}`),
  receipts: () => get<ReceiptRow[]>("api/receipts"),
  receipt: (id: number) => get<ReceiptDetail>(`api/receipts/${id}`),
  uploadReceipts: (files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    return post<UploadResult[]>("api/receipts", form);
  },
  mappingReview: () => get<MappingReviewItem[]>("api/mappings/review"),
  mappingCandidates: (productId: number) =>
    get<MappingCandidate[]>(`api/mappings/${productId}/candidates`),
  setMapping: (productId: number, action: MappingAction) =>
    post<Ok>(`api/mappings/${productId}`, action),
  crawler: () => get<CrawlerStatus>("api/crawler"),
  runCrawler: () => post<Ok>("api/crawler/run"),
};
