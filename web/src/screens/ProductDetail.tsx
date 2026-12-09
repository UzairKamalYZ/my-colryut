import { lazy, Suspense } from "react";
import { Link } from "@tanstack/react-router";
import { ArrowDownRight, ArrowLeft, ArrowUpRight, CalendarClock, Tag } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "@/components/page";
import { Skeleton } from "@/components/ui/skeleton";

// recharts is the heaviest dependency; load it only when a product is opened.
const PriceChart = lazy(() => import("@/components/PriceChart").then((m) => ({ default: m.PriceChart })));
import { MappingStatusPill, PromoPill, StatusPill } from "@/components/status";
import { useProduct } from "@/lib/queries";
import { capitalize, date, eur, eurDelta, pct } from "@/lib/format";
import type { Pattern, PriceChange } from "@/lib/types";

function explanationText(e: Pattern["explanation"]): { summary: string | null; extra: [string, string][] } {
  if (!e) return { summary: null, extra: [] };
  if (typeof e === "string") return { summary: e, extra: [] };
  const summary = typeof e.summary === "string" ? e.summary : null;
  const extra: [string, string][] = [];
  for (const [k, v] of Object.entries(e)) {
    if (k === "summary" || v == null || (Array.isArray(v) && v.length === 0)) continue;
    const label = capitalize(k.replace(/_/g, " "));
    extra.push([label, Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v) : String(v)]);
  }
  return { summary, extra };
}

function PatternCard({ p, unit }: { p: Pattern | null; unit: string }) {
  if (!p) return <EmptyBlock>No buying pattern yet.</EmptyBlock>;
  const { summary, extra } = explanationText(p.explanation);
  const facts: [string, string][] = [
    ["Cadence", capitalize(String(p.cadence))],
    ["Trips", String(p.trips)],
    ["Usual gap", p.median_interval_days != null ? `${p.median_interval_days} days` : "—"],
    ["Spread (IQR)", p.iqr_days != null ? `${p.iqr_days} days` : "—"],
    ["Typical amount", p.typical_qty != null ? `${p.typical_qty} ${unit === "kg" ? "kg" : "×"}` : "—"],
    ["Last bought", date(p.last_bought)],
  ];
  return (
    <Card>
      <CardHeader className="p-4 pb-2">
        <CardTitle className="font-display text-base">Buying pattern</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 p-4 pt-0">
        {p.runs_out_on ? (
          <p className="flex items-center gap-2 rounded-lg bg-surface p-3 text-sm">
            <CalendarClock aria-hidden="true" className="size-5 text-primary" />
            <span>
              Runs out around <strong className="font-semibold">{date(p.runs_out_on)}</strong>
            </span>
          </p>
        ) : null}
        {summary ? <p className="text-sm">{summary}</p> : null}
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
          {facts.map(([k, v]) => (
            <div key={k}>
              <dt className="text-xs text-muted-foreground">{k}</dt>
              <dd className="font-medium tabular">{v}</dd>
            </div>
          ))}
        </dl>
        {extra.length ? (
          <dl className="space-y-1 border-t pt-3 text-xs text-muted-foreground">
            {extra.map(([k, v]) => (
              <div key={k}>
                <dt className="inline font-medium">{k}: </dt>
                <dd className="inline">{v}</dd>
              </div>
            ))}
          </dl>
        ) : null}
      </CardContent>
    </Card>
  );
}

function ChangeRow({ c }: { c: PriceChange }) {
  if (c.field === "promo") {
    const on = c.new_value === "on" || c.new_value === "true";
    return (
      <TableRow>
        <TableCell className="tabular">{date(c.date)}</TableCell>
        <TableCell>
          <StatusPill tone={on ? "promo" : "neutral"} icon={Tag} label={on ? "Promo started" : "Promo ended"} />
        </TableCell>
        <TableCell />
      </TableRow>
    );
  }
  const up = (c.delta_cents ?? 0) > 0;
  return (
    <TableRow>
      <TableCell className="tabular">{date(c.date)}</TableCell>
      <TableCell className="tabular">
        {eur(Number(c.old_value))} → {eur(Number(c.new_value))}
      </TableCell>
      <TableCell className="text-right">
        <StatusPill
          tone={up ? "warning" : "success"}
          icon={up ? ArrowUpRight : ArrowDownRight}
          label={pct(c.delta_pct, { signed: true })}
          srLabel={`${up ? "price up" : "price down"} by ${eurDelta(c.delta_cents)}`}
        />
      </TableCell>
    </TableRow>
  );
}

export function ProductDetailScreen({ id }: { id: number }) {
  const q = useProduct(id);
  return (
    <>
      <Link to="/products" className="mb-4 inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline">
        <ArrowLeft aria-hidden="true" className="size-4" /> All products
      </Link>
      {q.isPending ? (
        <LoadingBlock rows={3} label="Loading product" />
      ) : q.isError ? (
        <ErrorBlock error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        (() => {
          const { product: p, pattern, snapshots, receipt_prices, changes } = q.data;
          const unit = p.unit === "kg" ? "kg" : "pc";
          return (
            <div className="space-y-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <h1 className="text-2xl font-bold md:text-3xl">{p.name}</h1>
                  <p className="mt-1 text-sm text-muted-foreground">
                    {[p.category, p.content, `art. ${p.article_no}`].filter(Boolean).join(" · ")}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <MappingStatusPill status={p.mapping_status} />
                    {p.promo_active ? <PromoPill /> : null}
                  </div>
                </div>
                <div className="text-right">
                  <p className="font-display text-3xl font-bold tabular">{eur(p.price_cents)}</p>
                  <p className="text-sm text-muted-foreground">{unit === "kg" ? "per kg" : "each"}, today</p>
                </div>
              </div>

              <div className="grid gap-5 lg:grid-cols-[2fr_1fr]">
                <Card>
                  <CardHeader className="p-4 pb-2">
                    <CardTitle className="font-display text-base">Price over time</CardTitle>
                  </CardHeader>
                  <CardContent className="p-4 pt-0">
                    <Suspense fallback={<Skeleton className="h-56 w-full md:h-72" />}>
                      <PriceChart snapshots={snapshots} receipts={receipt_prices} unitLabel={unit === "kg" ? "per kg" : "per item"} />
                    </Suspense>
                  </CardContent>
                </Card>
                <PatternCard p={pattern} unit={unit} />
              </div>

              <Card>
                <CardHeader className="p-4 pb-2">
                  <CardTitle className="font-display text-base">Price changes</CardTitle>
                </CardHeader>
                <CardContent className="p-4 pt-0">
                  {changes.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No changes recorded.</p>
                  ) : (
                    <Table>
                      <TableHeader>
                        <TableRow>
                          <TableHead>Date</TableHead>
                          <TableHead>Change</TableHead>
                          <TableHead className="text-right">Difference</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {changes.map((c, i) => (
                          <ChangeRow key={`${c.date}-${c.field}-${i}`} c={c} />
                        ))}
                      </TableBody>
                    </Table>
                  )}
                </CardContent>
              </Card>
            </div>
          );
        })()
      )}
    </>
  );
}
