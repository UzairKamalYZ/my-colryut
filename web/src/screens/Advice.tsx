import { Link } from "@tanstack/react-router";
import { PiggyBank } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyBlock, ErrorBlock, LoadingBlock, PageHeader } from "@/components/page";
import { ADVICE_META, ConfidencePill, PromoPill, StatusPill } from "@/components/status";
import { useAdvice } from "@/lib/queries";
import { date, eur } from "@/lib/format";
import type { Advice, AdviceKind } from "@/lib/types";

const KINDS: AdviceKind[] = ["buy_now", "delay", "bulk"];

const num = (v: unknown): number | null => (typeof v === "number" ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" ? v : null);

/** Kind-specific facts from `detail`, when the server sends them. */
function DetailLine({ a }: { a: Advice }) {
  const d = a.detail ?? {};
  if (a.kind === "buy_now" && d.trigger === "promo") {
    const before = num(d.price_14d_ago_cents);
    const now = num(d.price_cents);
    return (
      <p className="flex flex-wrap items-center gap-2 text-sm">
        <PromoPill label={str(d.promo_text) ?? "Promo"} />
        {now !== null ? (
          <span className="tabular">
            {before !== null && before > now ? <s className="text-muted-foreground">{eur(before)}</s> : null} {eur(now)}
          </span>
        ) : null}
        {str(d.promo_end) ? <span className="text-muted-foreground">until {date(str(d.promo_end))}</span> : null}
        {d.ends_soon === true ? <span className="font-semibold text-promo">ends soon</span> : null}
      </p>
    );
  }
  if ((a.kind === "delay" || a.kind === "buy_now") && num(d.price_14d_ago_cents) !== null) {
    return (
      <p className="text-sm tabular text-muted-foreground">
        14 days ago {eur(num(d.price_14d_ago_cents))} → now {eur(num(d.price_cents))}
        {str(d.runs_out_on) ? ` · runs out ${date(str(d.runs_out_on))}` : ""}
      </p>
    );
  }
  if (a.kind === "bulk" && num(d.unit_price_cents) !== null) {
    const unit = str(d.unit) ?? "";
    return (
      <p className="text-sm tabular text-muted-foreground">
        {str(d.variant_name)} {eur(num(d.price_cents))} ({eur(num(d.unit_price_cents))}/{unit}) instead of{" "}
        {eur(num(d.current_unit_price_cents))}/{unit}
        {num(d.days_to_use) !== null ? ` · used up in ~${num(d.days_to_use)} days` : ""}
      </p>
    );
  }
  return null;
}

function AdviceCard({ a }: { a: Advice }) {
  return (
    <Card>
      <CardContent className="space-y-2 p-4">
        <div className="flex items-start justify-between gap-3">
          <Link
            to="/products/$id"
            params={{ id: String(a.product_id) }}
            className="font-display font-semibold hover:text-primary hover:underline"
          >
            {a.name}
          </Link>
          <p className="flex shrink-0 items-center gap-1 font-display font-bold text-success tabular">
            <PiggyBank aria-hidden="true" className="size-4" />
            <span className="sr-only">Saves </span>
            {a.saving_cents <= 1 ? "promo" : eur(a.saving_cents)}
          </p>
        </div>
        <p className="text-sm">{a.reason}</p>
        <DetailLine a={a} />
        <ConfidencePill confidence={a.confidence} />
      </CardContent>
    </Card>
  );
}

export function AdviceScreen() {
  const advice = useAdvice();
  return (
    <>
      <PageHeader title="Advice" description="What to buy now, what can wait and what to buy in bulk." />
      {advice.isPending ? (
        <LoadingBlock rows={4} label="Loading advice" />
      ) : advice.isError ? (
        <ErrorBlock error={advice.error} onRetry={() => void advice.refetch()} />
      ) : (
        <div className="space-y-8">
          {KINDS.map((kind) => {
            const m = ADVICE_META[kind];
            const items = advice.data.filter((a) => a.kind === kind).sort((x, y) => y.saving_cents - x.saving_cents);
            const total = items.reduce((s, a) => s + a.saving_cents, 0);
            return (
              <section key={kind} id={kind} aria-labelledby={`${kind}-h`} className="scroll-mt-20">
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  <h2 id={`${kind}-h`} className="text-lg font-semibold">
                    <StatusPill tone={m.tone} icon={m.icon} label={`${m.label} (${items.length})`} className="text-sm" />
                  </h2>
                  {items.length ? (
                    <span className="text-sm text-muted-foreground tabular">up to {eur(total)} saved</span>
                  ) : null}
                </div>
                <p className="mb-3 text-sm text-muted-foreground">{m.blurb}</p>
                {items.length ? (
                  <div className="grid gap-3 md:grid-cols-2">
                    {items.map((a) => (
                      <AdviceCard key={`${a.kind}-${a.product_id}`} a={a} />
                    ))}
                  </div>
                ) : (
                  <EmptyBlock>Nothing here right now.</EmptyBlock>
                )}
              </section>
            );
          })}
        </div>
      )}
    </>
  );
}
