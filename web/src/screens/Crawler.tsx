import { CalendarClock, Play, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { EmptyBlock, ErrorBlock, LoadingBlock, PageHeader } from "@/components/page";
import { CrawlStatusPill } from "@/components/status";
import { useCrawler, useRunCrawler } from "@/lib/queries";
import { ApiError } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { Backoff, CrawlRun } from "@/lib/types";

function duration(r: CrawlRun): string {
  if (!r.finished_at) return "—";
  const s = Math.round((Date.parse(r.finished_at) - Date.parse(r.started_at)) / 1000);
  return s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`;
}

function BackoffBanner({ backoff, now = Date.now() }: { backoff: Backoff; now?: number }) {
  const active = Date.parse(backoff.blocked_until) > now;
  return (
    <div
      role="status"
      className={
        active
          ? "mb-5 flex gap-3 rounded-xl border border-danger/40 bg-danger/10 p-4"
          : "mb-5 flex gap-3 rounded-xl border border-warning/40 bg-warning/10 p-4"
      }
    >
      <ShieldAlert aria-hidden="true" className={active ? "size-6 shrink-0 text-danger" : "size-6 shrink-0 text-warning"} />
      <div className="text-sm">
        <p className="font-semibold">
          {active ? "Colruyt is blocking the crawler" : "Backoff after a block"} (level {backoff.level})
        </p>
        <p className="mt-0.5">
          {active
            ? `No requests until ${dateTime(backoff.blocked_until)}.`
            : `The backoff ended ${dateTime(backoff.blocked_until)}; the next scheduled run will try again.`}{" "}
          Predictions use the last receipt prices for products without a recent crawl.
        </p>
      </div>
    </div>
  );
}

export function CrawlerScreen() {
  const crawler = useCrawler();
  const run = useRunCrawler();

  const runNow = () =>
    run.mutate(undefined, {
      onSuccess: () => toast.success("Crawl requested. It starts within a minute."),
      onError: (e) =>
        toast.error(e instanceof ApiError ? e.detail : "Could not start a crawl", {
          description: e instanceof ApiError && e.status === 429 ? "Run now has a 15-minute cooldown." : undefined,
        }),
    });

  return (
    <>
      <PageHeader
        title="Crawler"
        description="Nightly price check on colruyt.be for the products you buy. It backs off when Colruyt blocks it."
        actions={
          <Button onClick={runNow} disabled={run.isPending || crawler.data?.run_now_pending}>
            <Play aria-hidden="true" />
            {crawler.data?.run_now_pending ? "Run requested" : "Run now"}
          </Button>
        }
      />
      {crawler.isPending ? (
        <LoadingBlock rows={4} label="Loading crawler status" />
      ) : crawler.isError ? (
        <ErrorBlock error={crawler.error} onRetry={() => void crawler.refetch()} />
      ) : (
        <>
          {crawler.data.backoff ? <BackoffBanner backoff={crawler.data.backoff} /> : null}
          <p className="mb-4 flex items-center gap-2 text-sm text-muted-foreground">
            <CalendarClock aria-hidden="true" className="size-4" />
            Next scheduled run: {dateTime(crawler.data.next_run_at)}
          </p>
          {crawler.data.runs.length === 0 ? (
            <EmptyBlock>No crawl has run yet.</EmptyBlock>
          ) : (
            <Card>
              <CardContent className="p-2 md:p-4">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Started</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="text-right">Products</TableHead>
                      <TableHead className="hidden sm:table-cell">Trigger</TableHead>
                      <TableHead className="hidden sm:table-cell">Took</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {crawler.data.runs.map((r) => (
                      <TableRow key={r.id}>
                        <TableCell className="whitespace-nowrap tabular">
                          {dateTime(r.started_at)}
                          {r.error ? <span className="block max-w-[14rem] whitespace-normal text-xs text-muted-foreground">{r.error}</span> : null}
                        </TableCell>
                        <TableCell>
                          <CrawlStatusPill status={r.status} blocked={Boolean(r.blocked)} />
                        </TableCell>
                        <TableCell className="text-right tabular">
                          {r.products_ok}
                          {r.products_failed ? <span className="text-danger"> / {r.products_failed} failed</span> : null}
                        </TableCell>
                        <TableCell className="hidden capitalize sm:table-cell">{r.trigger}</TableCell>
                        <TableCell className="hidden tabular sm:table-cell">{duration(r)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>
          )}
        </>
      )}
    </>
  );
}
