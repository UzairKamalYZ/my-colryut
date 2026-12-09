import { useEffect, useState } from "react";
import { Link } from "@tanstack/react-router";
import { ChevronRight, Search } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Card } from "@/components/ui/card";
import { EmptyBlock, ErrorBlock, LoadingBlock, PageHeader } from "@/components/page";
import { MappingStatusPill, PromoPill } from "@/components/status";
import { useProducts } from "@/lib/queries";
import { capitalize, date, eur } from "@/lib/format";

const CADENCES = ["", "weekly", "biweekly", "monthly", "irregular", "one-off"] as const;

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function ProductsScreen() {
  const [q, setQ] = useState("");
  const [cadence, setCadence] = useState<string>("");
  const debouncedQ = useDebounced(q.trim(), 250);
  const products = useProducts(debouncedQ, cadence);

  return (
    <>
      <PageHeader title="Products" description="Everything you've bought, how often, and what it costs now." />
      <div className="mb-4 space-y-3">
        <label className="relative block">
          <span className="sr-only">Search products</span>
          <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search by name or article number"
            className="h-10 pl-9"
          />
        </label>
        <Tabs value={cadence} onValueChange={setCadence}>
          <div className="-mx-4 overflow-x-auto px-4 md:mx-0 md:px-0">
            <TabsList aria-label="Filter by cadence">
              {CADENCES.map((c) => (
                <TabsTrigger key={c || "all"} value={c}>
                  {c ? capitalize(c) : "All"}
                </TabsTrigger>
              ))}
            </TabsList>
          </div>
        </Tabs>
      </div>

      {products.isPending ? (
        <LoadingBlock rows={5} label="Loading products" />
      ) : products.isError ? (
        <ErrorBlock error={products.error} onRetry={() => void products.refetch()} />
      ) : products.data.length === 0 ? (
        <EmptyBlock>No products match.</EmptyBlock>
      ) : (
        <Card>
          <p className="sr-only" aria-live="polite">
            {products.data.length} products
          </p>
          <ul className="divide-y divide-border">
            {products.data.map((p) => (
              <li key={p.id}>
                <Link
                  to="/products/$id"
                  params={{ id: String(p.id) }}
                  className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-surface"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium">{p.name}</p>
                    <p className="text-xs text-muted-foreground">
                      {capitalize(String(p.cadence))} · {p.trips} trips · last {date(p.last_bought)}
                      {p.runs_out_on ? ` · runs out ${date(p.runs_out_on)}` : ""}
                    </p>
                    {p.promo_active || (p.mapping !== "auto" && p.mapping !== "confirmed") ? (
                      <div className="mt-1 flex flex-wrap gap-1.5">
                        {p.promo_active ? <PromoPill /> : null}
                        {p.mapping !== "auto" && p.mapping !== "confirmed" ? <MappingStatusPill status={p.mapping} /> : null}
                      </div>
                    ) : null}
                  </div>
                  <div className="shrink-0 text-right">
                    <p className="font-semibold tabular">{eur(p.price_cents)}</p>
                    <p className="text-xs text-muted-foreground">{p.unit === "kg" ? "per kg" : "each"}</p>
                  </div>
                  <ChevronRight aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}
