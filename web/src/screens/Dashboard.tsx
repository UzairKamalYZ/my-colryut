import { Link } from "@tanstack/react-router";
import { ArrowDownRight, ArrowRight, ArrowUpRight, CalendarDays, Minus, Radar, ShoppingBasket } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBlock, LoadingBlock, PageHeader } from "@/components/page";
import { ADVICE_META, CrawlStatusPill, StatusPill } from "@/components/status";
import { useBasket, useSummary } from "@/lib/queries";
import { date, dateTime, eur, eurDelta, pct, qty, tripType, weekday } from "@/lib/format";
import type { AdviceKind, BasketItem, Summary } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Up/down/flat indicator; for spending, up is bad (warning) and down is good (success). */
function Delta({ cents, points, label }: { cents: number; points: number | null; label: string }) {
  const Icon = cents > 0 ? ArrowUpRight : cents < 0 ? ArrowDownRight : Minus;
  const tone = cents > 0 ? "text-warning" : cents < 0 ? "text-success" : "text-muted-foreground";
  const word = cents > 0 ? "more" : cents < 0 ? "less" : "same";
  return (
    <p className={cn("mt-1 flex flex-wrap items-center gap-1 text-sm font-semibold tabular", tone)}>
      <Icon aria-hidden="true" className="size-4" />
      <span>
        {eurDelta(cents)}
        {points !== null ? ` (${pct(points, { signed: true })})` : ""}
      </span>
      <span className="font-normal text-muted-foreground">
        <span className="sr-only">{word} </span>
        {label}
      </span>
    </p>
  );
}

function NextTripCard({ s }: { s: Summary }) {
  const t = s.next_trip;
  return (
    <Card className="overflow-hidden border-primary/30 shadow-elegant">
      <CardContent className="p-5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="flex items-center gap-1.5 text-sm font-medium text-muted-foreground">
              <CalendarDays aria-hidden="true" className="size-4" /> Next trip
            </p>
            <p className="mt-1 font-display text-2xl font-bold">
              {weekday(t.date)} {date(t.date)}
            </p>
            <p className="text-sm text-muted-foreground">
              {tripType(t.trip_type)} · {t.item_count} items
            </p>
          </div>
          <div className="text-right">
            <p className="text-sm text-muted-foreground">Predicted</p>
            <p className="font-display text-3xl font-bold tabular">{eur(t.total_cents)}</p>
          </div>
        </div>
        <Delta cents={s.diff_cents} points={s.diff_pct} label="vs last week" />
        <p className="mt-2 text-xs text-muted-foreground">{t.reason}</p>
      </CardContent>
    </Card>
  );
}

function Tile({ title, value, children }: { title: string; value: string; children?: React.ReactNode }) {
  return (
    <Card>
      <CardContent className="p-4">
        <p className="text-sm font-medium text-muted-foreground">{title}</p>
        <p className="mt-1 font-display text-xl font-semibold tabular">{value}</p>
        {children}
      </CardContent>
    </Card>
  );
}

function Comparisons({ s }: { s: Summary }) {
  const next = s.next_trip.total_cents;
  const vsThis = next - s.this_week_cents;
  const thisPts = s.this_week_cents ? Math.round((vsThis / s.this_week_cents) * 1000) / 10 : null;
  const vsLast = next - s.last_week_cents;
  const lastPts = s.last_week_cents ? Math.round((vsLast / s.last_week_cents) * 1000) / 10 : null;
  const effect = s.price_effect_cents;
  return (
    <section aria-labelledby="compare-h" className="grid grid-cols-1 gap-3 sm:grid-cols-3">
      <h2 id="compare-h" className="sr-only">
        Comparisons
      </h2>
      <Tile title="This week so far" value={eur(s.this_week_cents)}>
        <Delta cents={vsThis} points={thisPts} label="next trip vs this week" />
      </Tile>
      <Tile title="Last week" value={eur(s.last_week_cents)}>
        <Delta cents={vsLast} points={lastPts} label="next trip vs last week" />
      </Tile>
      <Tile title="Price effect" value={eurDelta(effect)}>
        <p className="mt-1 text-sm text-muted-foreground">
          Last week's basket at today's prices is{" "}
          {effect > 0 ? "more expensive" : effect < 0 ? "cheaper" : "the same"}.
        </p>
      </Tile>
    </section>
  );
}

function AdviceCounts({ s }: { s: Summary }) {
  const kinds: AdviceKind[] = ["buy_now", "delay", "bulk"];
  return (
    <section aria-labelledby="advice-h">
      <div className="mb-2 flex items-center justify-between">
        <h2 id="advice-h" className="text-lg font-semibold">
          Advice
        </h2>
        <Link to="/advice" className="flex items-center gap-1 text-sm font-medium text-primary hover:underline">
          All advice <ArrowRight aria-hidden="true" className="size-4" />
        </Link>
      </div>
      <div className="grid grid-cols-3 gap-3">
        {kinds.map((k) => {
          const m = ADVICE_META[k];
          return (
            <Link
              key={k}
              to="/advice"
              hash={k}
              className="rounded-xl border bg-card p-3 shadow transition-colors hover:bg-surface"
              aria-label={`${m.label}: ${s.advice_counts[k]} items`}
            >
              <StatusPill tone={m.tone} icon={m.icon} label={m.label} />
              <p className="mt-2 font-display text-2xl font-bold tabular">{s.advice_counts[k]}</p>
            </Link>
          );
        })}
      </div>
    </section>
  );
}

function LastCrawl({ s }: { s: Summary }) {
  const src = { crawl: "nightly crawl", receipt: "your last receipts", mixed: "crawl, with receipt prices as fallback" }[s.prices_from];
  return (
    <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
      <Radar aria-hidden="true" className="size-4" />
      {s.last_crawl ? (
        <>
          Last crawl {dateTime(s.last_crawl.started_at)}
          <CrawlStatusPill status={s.last_crawl.status} />
        </>
      ) : (
        "No crawl yet"
      )}
      <span>Prices from {src}.</span>
      <Link to="/crawler" className="font-medium text-primary hover:underline">
        Crawler status
      </Link>
    </p>
  );
}

function BasketList({ items }: { items: BasketItem[] }) {
  return (
    <ul className="divide-y divide-border">
      {items.map((it) => (
        <li key={it.product_id} className="flex items-start justify-between gap-3 py-2.5">
          <div className="min-w-0">
            <Link
              to="/products/$id"
              params={{ id: String(it.product_id) }}
              className="font-medium hover:text-primary hover:underline"
            >
              {it.name}
            </Link>
            <p className="text-xs text-muted-foreground">{it.reason}</p>
          </div>
          <div className="shrink-0 text-right text-sm tabular">
            <p className="font-semibold">{it.cost_cents === null ? "No price" : eur(it.cost_cents)}</p>
            <p className="text-xs text-muted-foreground">
              {qty(it.qty, it.unit)}
              {it.price_source === "receipt" ? " · receipt price" : ""}
            </p>
          </div>
        </li>
      ))}
    </ul>
  );
}

export function DashboardScreen() {
  const summary = useSummary();
  const basket = useBasket();

  return (
    <>
      <PageHeader title="Dashboard" description="Your next Colruyt basket, what it costs and what changed." />
      {summary.isPending ? (
        <LoadingBlock rows={3} label="Loading summary" />
      ) : summary.isError ? (
        <ErrorBlock error={summary.error} onRetry={() => void summary.refetch()} />
      ) : (
        <div className="space-y-6">
          <NextTripCard s={summary.data} />
          <Comparisons s={summary.data} />
          <AdviceCounts s={summary.data} />
          <LastCrawl s={summary.data} />
        </div>
      )}

      <Card className="mt-6">
        <CardHeader className="p-4 pb-2 md:p-6 md:pb-2">
          <CardTitle className="flex items-center gap-2 font-display text-lg">
            <ShoppingBasket aria-hidden="true" className="size-5 text-primary" /> Predicted basket
          </CardTitle>
          {basket.data ? (
            <CardDescription>
              {basket.data.items.length} items · {eur(basket.data.total_cents)}
            </CardDescription>
          ) : null}
        </CardHeader>
        <CardContent className="p-4 pt-0 md:p-6 md:pt-0">
          {basket.isPending ? (
            <LoadingBlock rows={2} label="Loading basket" />
          ) : basket.isError ? (
            <ErrorBlock error={basket.error} onRetry={() => void basket.refetch()} />
          ) : (
            <BasketList items={basket.data.items} />
          )}
        </CardContent>
      </Card>
    </>
  );
}
