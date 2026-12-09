/**
 * In-browser mock of the colruyt-intel API, enabled with `VITE_MOCK=1` and used by the
 * tests. It serves the fixture JSON in ./fixtures and mimics the server's rules that the
 * UI depends on: POSTs without `X-Requested-With: colruyt-intel` get 403, the crawler
 * "Run now" has a cooldown (429), and uploads report a status per file.
 */
import type {
  Advice,
  Basket,
  CrawlerStatus,
  MappingCandidate,
  MappingReviewItem,
  ProductDetail,
  ProductRow,
  ReceiptDetail,
  ReceiptRow,
  Summary,
  UploadResult,
} from "@/lib/types";
import { CSRF_HEADER, CSRF_VALUE, type FetchLike } from "@/lib/api";
import adviceJson from "./fixtures/advice.json";
import basketJson from "./fixtures/basket.json";
import crawlerJson from "./fixtures/crawler.json";
import candidatesJson from "./fixtures/mapping-candidates.json";
import reviewJson from "./fixtures/mappings-review.json";
import productDetailsJson from "./fixtures/product-details.json";
import productsJson from "./fixtures/products.json";
import receiptDetailsJson from "./fixtures/receipt-details.json";
import receiptsJson from "./fixtures/receipts.json";
import summaryJson from "./fixtures/summary.json";

export const fixtures = {
  summary: summaryJson as Summary,
  basket: basketJson as Basket,
  advice: adviceJson as Advice[],
  products: productsJson as ProductRow[],
  productDetails: productDetailsJson as unknown as Record<string, ProductDetail>,
  receipts: receiptsJson as ReceiptRow[],
  receiptDetails: receiptDetailsJson as unknown as Record<string, ReceiptDetail>,
  review: reviewJson as MappingReviewItem[],
  candidates: candidatesJson as unknown as Record<string, MappingCandidate[]>,
  crawler: crawlerJson as CrawlerStatus,
};

interface MockState {
  receipts: ReceiptRow[];
  review: MappingReviewItem[];
  crawler: CrawlerStatus;
  lastRunNow: number | null;
}

const clone = <T>(v: T): T => structuredClone(v);

let state: MockState = freshState();

function freshState(): MockState {
  return {
    receipts: clone(fixtures.receipts),
    review: clone(fixtures.review),
    crawler: clone(fixtures.crawler),
    lastRunNow: null,
  };
}

/** Reset mutable mock state (tests call this between cases). */
export function resetMockState(): void {
  state = freshState();
}

const COOLDOWN_MS = 15 * 60 * 1000;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const notFound = () => json({ detail: "Not found" }, 404);

function headerValue(init: RequestInit | undefined, name: string): string | null {
  const h = new Headers(init?.headers);
  return h.get(name);
}

function handleUpload(body: BodyInit | null | undefined): Response {
  if (!(body instanceof FormData)) return json({ detail: "Expected multipart files" }, 422);
  const files = body.getAll("files").filter((f): f is File => f instanceof File);
  // Receipt PDFs are named MMDDYYYY.pdf; treat a known date as the same receipt.
  const known = new Set(
    state.receipts.map((r) => {
      const [y, m, d] = r.purchased_at.slice(0, 10).split("-");
      return `${m}${d}${y}.pdf`;
    }),
  );
  const seen = new Set<string>();
  const results: UploadResult[] = files.map((file) => {
    const name = file.name;
    const isPdf = /\.pdf$/i.test(name) && (!file.type || file.type === "application/pdf");
    const isPhoto = /\.(jpe?g|png|webp)$/i.test(name);
    if (!isPdf && !isPhoto) {
      return { filename: name, status: "failed", reason: "not a PDF or photo (JPG/PNG/WebP)", receipt_id: null };
    }
    if (seen.has(name) || known.has(name.toLowerCase()) || /duplicate|dup/i.test(name)) {
      return {
        filename: name,
        status: "duplicate",
        reason: "Already imported (same receipt)",
        receipt_id: state.receipts[0]?.id ?? null,
      };
    }
    seen.add(name);
    const id = Math.max(0, ...state.receipts.map((r) => r.id)) + 1;
    const row: ReceiptRow = {
      id,
      purchased_at: "2026-12-08T18:02:00",
      store_name: "Colruyt Woluwe-St-Pierre",
      paid_cents: 3412,
      lines: 9,
      status: "ok",
      trip_type: "top_up",
    };
    state.receipts = [row, ...state.receipts];
    return { filename: name, status: "imported", reason: null, receipt_id: id };
  });
  return json(results);
}

function handleRunNow(): Response {
  const now = Date.now();
  if (state.lastRunNow !== null && now - state.lastRunNow < COOLDOWN_MS) {
    const mins = Math.ceil((COOLDOWN_MS - (now - state.lastRunNow)) / 60000);
    return json({ detail: `A run was requested recently; try again in ${mins} min.` }, 429);
  }
  state.lastRunNow = now;
  state.crawler = { ...state.crawler, run_now_pending: true };
  return json({ ok: true });
}

function route(method: string, path: string, init?: RequestInit): Response {
  const url = new URL(path, "http://mock.local/");
  const p = url.pathname.replace(/^\/+/, "");
  let m: RegExpMatchArray | null;

  if (method === "POST") {
    if (headerValue(init, CSRF_HEADER) !== CSRF_VALUE) {
      return json({ detail: "Missing X-Requested-With header" }, 403);
    }
    if (p === "api/receipts") return handleUpload(init?.body);
    if (p === "api/crawler/run") return handleRunNow();
    if ((m = p.match(/^api\/mappings\/(\d+)$/))) {
      const id = Number(m[1]);
      const body = JSON.parse(String(init?.body ?? "{}")) as { action?: string; technical_article_no?: string };
      if (!["confirm", "ignore", "set"].includes(body.action ?? "")) {
        return json({ detail: "Unknown action" }, 422);
      }
      if (body.action === "set" && !/^\d{3,}$/.test(body.technical_article_no ?? "")) {
        return json({ detail: "technical_article_no must be digits" }, 422);
      }
      state.review = state.review.filter((r) => r.product_id !== id);
      return json({ ok: true });
    }
    return notFound();
  }

  if (p === "healthz") return json({ ok: true });
  if (p === "api/summary") return json(fixtures.summary);
  if (p === "api/basket") return json(fixtures.basket);
  if (p === "api/advice") return json(fixtures.advice);
  if (p === "api/products") {
    const q = (url.searchParams.get("q") ?? "").trim().toLowerCase();
    const cadence = url.searchParams.get("cadence");
    return json(
      fixtures.products.filter(
        (r) =>
          (!q || r.name.toLowerCase().includes(q) || r.article_no.includes(q)) &&
          (!cadence || r.cadence === cadence),
      ),
    );
  }
  if ((m = p.match(/^api\/products\/(\d+)$/))) {
    const d = fixtures.productDetails[m[1]];
    return d ? json(d) : notFound();
  }
  if (p === "api/receipts") return json(state.receipts);
  if ((m = p.match(/^api\/receipts\/(\d+)$/))) {
    const d = fixtures.receiptDetails[m[1]];
    if (d) return json(d);
    const row = state.receipts.find((r) => r.id === Number(m![1]));
    return row ? json({ receipt: row, lines: [] }) : notFound();
  }
  if (p === "api/mappings/review") return json(state.review);
  if ((m = p.match(/^api\/mappings\/(\d+)\/candidates$/))) {
    return json(fixtures.candidates[m[1]] ?? []);
  }
  if (p === "api/crawler") return json(state.crawler);
  return notFound();
}

export function createMockFetch({ latencyMs = 0 }: { latencyMs?: number } = {}): FetchLike {
  return async (input, init) => {
    if (latencyMs > 0) await new Promise((r) => setTimeout(r, latencyMs));
    return route((init?.method ?? "GET").toUpperCase(), input, init);
  };
}
