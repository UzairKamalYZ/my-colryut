import { api, ApiError, setFetchImpl, type FetchLike } from "./api";
import { createMockFetch, resetMockState } from "@/mocks/handlers";

interface Call {
  url: string;
  init?: RequestInit;
}

function recordingFetch(body: unknown = { ok: true }, status = 200) {
  const calls: Call[] = [];
  const impl: FetchLike = async (url, init) => {
    calls.push({ url, init });
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  };
  return { calls, impl };
}

describe("api client", () => {
  it("uses relative URLs with no leading slash", async () => {
    const { calls, impl } = recordingFetch([]);
    setFetchImpl(impl);
    await api.summary();
    await api.products({ q: "milk", cadence: "weekly" });
    await api.product(7);
    await api.mappingCandidates(6);
    await api.runCrawler();
    expect(calls.map((c) => c.url)).toEqual([
      "api/summary",
      "api/products?q=milk&cadence=weekly",
      "api/products/7",
      "api/mappings/6/candidates",
      "api/crawler/run",
    ]);
    for (const c of calls) expect(c.url.startsWith("/")).toBe(false);
  });

  it("omits empty query parameters", async () => {
    const { calls, impl } = recordingFetch([]);
    setFetchImpl(impl);
    await api.products({ q: "", cadence: undefined });
    expect(calls[0].url).toBe("api/products");
  });

  it("sends X-Requested-With: colruyt-intel on every POST", async () => {
    const { calls, impl } = recordingFetch();
    setFetchImpl(impl);
    await api.runCrawler();
    await api.setMapping(3, { action: "set", technical_article_no: "7504211" });
    await api.uploadReceipts([new File(["%PDF"], "a.pdf", { type: "application/pdf" })]);
    expect(calls).toHaveLength(3);
    for (const c of calls) {
      expect(c.init?.method).toBe("POST");
      expect(new Headers(c.init?.headers).get("X-Requested-With")).toBe("colruyt-intel");
    }
    expect(JSON.parse(String(calls[1].init?.body))).toEqual({
      action: "set",
      technical_article_no: "7504211",
    });
    expect(new Headers(calls[1].init?.headers).get("Content-Type")).toBe("application/json");
    // Multipart: no explicit Content-Type so the browser adds the boundary.
    expect(calls[2].init?.body).toBeInstanceOf(FormData);
    expect(new Headers(calls[2].init?.headers).get("Content-Type")).toBeNull();
  });

  it("does not send the CSRF header on GETs", async () => {
    const { calls, impl } = recordingFetch([]);
    setFetchImpl(impl);
    await api.advice();
    expect(new Headers(calls[0].init?.headers).get("X-Requested-With")).toBeNull();
  });

  it("raises ApiError with the server's detail", async () => {
    const { impl } = recordingFetch({ detail: "Cooldown: try again in 12 min." }, 429);
    setFetchImpl(impl);
    await expect(api.runCrawler()).rejects.toMatchObject({
      name: "ApiError",
      status: 429,
      detail: "Cooldown: try again in 12 min.",
    });
  });
});

describe("mock layer", () => {
  beforeEach(() => {
    resetMockState();
    setFetchImpl(createMockFetch());
  });

  it("rejects POSTs without the CSRF header with 403, like the server", async () => {
    const res = await createMockFetch()("api/crawler/run", { method: "POST" });
    expect(res.status).toBe(403);
  });

  it("enforces the run-now cooldown", async () => {
    await expect(api.runCrawler()).resolves.toEqual({ ok: true });
    const err = await api.runCrawler().catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(429);
  });

  it("gives each uploaded file its own status", async () => {
    const results = await api.uploadReceipts([
      new File(["hello"], "notes.txt", { type: "text/plain" }),
      new File(["%PDF"], "12042026.pdf", { type: "application/pdf" }),
      new File(["%PDF"], "12082026.pdf", { type: "application/pdf" }),
    ]);
    expect(results.map((r) => r.status)).toEqual(["rejected", "duplicate", "imported"]);
  });
});
