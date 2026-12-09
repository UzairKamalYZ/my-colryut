import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import type { MappingAction } from "./types";

export const keys = {
  summary: ["summary"] as const,
  basket: ["basket"] as const,
  advice: ["advice"] as const,
  products: (q: string, cadence: string) => ["products", q, cadence] as const,
  product: (id: number) => ["product", id] as const,
  receipts: ["receipts"] as const,
  receipt: (id: number) => ["receipt", id] as const,
  review: ["mappings", "review"] as const,
  candidates: (id: number) => ["mappings", "candidates", id] as const,
  crawler: ["crawler"] as const,
};

export const useSummary = () => useQuery({ queryKey: keys.summary, queryFn: api.summary });
export const useBasket = () => useQuery({ queryKey: keys.basket, queryFn: api.basket });
export const useAdvice = () => useQuery({ queryKey: keys.advice, queryFn: api.advice });

export const useProducts = (q: string, cadence: string) =>
  useQuery({
    queryKey: keys.products(q, cadence),
    queryFn: () => api.products({ q, cadence }),
    placeholderData: (prev) => prev,
  });

export const useProduct = (id: number) =>
  useQuery({ queryKey: keys.product(id), queryFn: () => api.product(id) });

export const useReceipts = () => useQuery({ queryKey: keys.receipts, queryFn: api.receipts });

export const useReceipt = (id: number | null) =>
  useQuery({
    queryKey: keys.receipt(id ?? -1),
    queryFn: () => api.receipt(id as number),
    enabled: id !== null,
  });

export const useMappingReview = () => useQuery({ queryKey: keys.review, queryFn: api.mappingReview });

/** Candidates cost one live search call on the server, so only fetch them on demand. */
export const useCandidates = (id: number, enabled: boolean) =>
  useQuery({
    queryKey: keys.candidates(id),
    queryFn: () => api.mappingCandidates(id),
    enabled,
    staleTime: 10 * 60 * 1000,
  });

export const useCrawler = () =>
  useQuery({ queryKey: keys.crawler, queryFn: api.crawler, refetchInterval: 30_000 });

export function useUploadReceipts() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.uploadReceipts,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.receipts });
      void qc.invalidateQueries({ queryKey: keys.summary });
    },
  });
}

export function useSetMapping() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ productId, action }: { productId: number; action: MappingAction }) =>
      api.setMapping(productId, action),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.review });
      void qc.invalidateQueries({ queryKey: ["products"] });
    },
  });
}

export function useRunCrawler() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.runCrawler,
    onSettled: () => void qc.invalidateQueries({ queryKey: keys.crawler }),
  });
}
