import { useState, type FormEvent } from "react";
import { Check, EyeOff, Search as ListSearch } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { EmptyBlock, ErrorBlock, LoadingBlock, PageHeader } from "@/components/page";
import { MappingStatusPill } from "@/components/status";
import { useCandidates, useMappingReview, useSetMapping } from "@/lib/queries";
import { ApiError } from "@/lib/api";
import { eur } from "@/lib/format";
import type { MappingAction, MappingReviewItem } from "@/lib/types";

function useMappingAction(item: MappingReviewItem, onDone?: () => void) {
  const m = useSetMapping();
  const run = (action: MappingAction, message: string) =>
    m.mutate(
      { productId: item.product_id, action },
      {
        onSuccess: () => {
          toast.success(message);
          onDone?.();
        },
        onError: (e) => toast.error(e instanceof ApiError ? e.detail : "Could not save the mapping"),
      },
    );
  return { run, pending: m.isPending };
}

function CandidatesDialog({ item, open, onOpenChange }: { item: MappingReviewItem; open: boolean; onOpenChange: (o: boolean) => void }) {
  const candidates = useCandidates(item.product_id, open);
  const [typed, setTyped] = useState("");
  const { run, pending } = useMappingAction(item, () => onOpenChange(false));
  const valid = /^\d{3,}$/.test(typed.trim());

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (valid) run({ action: "set", technical_article_no: typed.trim() }, `${item.name} mapped to ${typed.trim()}`);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] overflow-y-auto rounded-xl">
        <DialogHeader>
          <DialogTitle className="font-display">Choose a catalog product</DialogTitle>
          <DialogDescription>
            For “{item.name}” (art. {item.article_no}). Results come from one live search on colruyt.be.
          </DialogDescription>
        </DialogHeader>
        {candidates.isPending ? (
          <LoadingBlock rows={2} label="Searching the catalog" />
        ) : candidates.isError ? (
          <ErrorBlock error={candidates.error} onRetry={() => void candidates.refetch()} />
        ) : candidates.data.length === 0 ? (
          <p className="text-sm text-muted-foreground">No candidates found. Type the technical number below.</p>
        ) : (
          <ul className="divide-y divide-border">
            {candidates.data.map((c) => (
              <li key={c.technical_article_no} className="flex items-center justify-between gap-3 py-2.5">
                <div className="min-w-0">
                  <p className="font-medium">{c.name}</p>
                  <p className="text-xs text-muted-foreground tabular">
                    {[c.content, c.technical_article_no, c.price_cents != null ? eur(c.price_cents) : null].filter(Boolean).join(" · ")}
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={pending}
                  onClick={() =>
                    run({ action: "set", technical_article_no: c.technical_article_no, name: c.name, content: c.content }, `${item.name} mapped to ${c.name}`)
                  }
                  aria-label={`Use ${c.name}`}
                >
                  Use this
                </Button>
              </li>
            ))}
          </ul>
        )}
        <form onSubmit={submit} className="space-y-2 border-t pt-4">
          <label htmlFor={`tech-${item.product_id}`} className="text-sm font-medium">
            Or type a technical article number
          </label>
          <div className="flex gap-2">
            <Input
              id={`tech-${item.product_id}`}
              inputMode="numeric"
              pattern="\d{3,}"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              placeholder="e.g. 7504211"
              aria-invalid={typed !== "" && !valid}
            />
            <Button type="submit" disabled={!valid || pending}>
              Save
            </Button>
          </div>
          {typed !== "" && !valid ? <p className="text-xs text-danger">Digits only, at least 3.</p> : null}
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ReviewCard({ item }: { item: MappingReviewItem }) {
  const [open, setOpen] = useState(false);
  const { run, pending } = useMappingAction(item);
  return (
    <Card>
      <CardContent className="space-y-3 p-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="font-display font-semibold">{item.name}</p>
            <p className="text-xs text-muted-foreground">Receipt article {item.article_no}</p>
          </div>
          <MappingStatusPill status={item.status} />
        </div>
        {item.technical_article_no ? (
          <p className="rounded-lg bg-surface p-3 text-sm">
            Suggested: <strong className="font-semibold">{item.catalog_name ?? "—"}</strong>
            <span className="block text-xs text-muted-foreground tabular">
              {item.technical_article_no}
              {item.confidence != null ? ` · ${Math.round(item.confidence * 100)} % match` : ""}
            </span>
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">No catalog match found automatically.</p>
        )}
        <div className="flex flex-wrap gap-2">
          {item.technical_article_no ? (
            <Button size="sm" disabled={pending} onClick={() => run({ action: "confirm" }, `${item.name} confirmed`)}>
              <Check aria-hidden="true" /> Confirm
            </Button>
          ) : null}
          <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
            <ListSearch aria-hidden="true" /> Choose…
          </Button>
          <Button
            size="sm"
            variant="ghost"
            disabled={pending}
            onClick={() => run({ action: "ignore" }, `${item.name} ignored for price tracking`)}
          >
            <EyeOff aria-hidden="true" /> Ignore
          </Button>
        </div>
      </CardContent>
      <CandidatesDialog item={item} open={open} onOpenChange={setOpen} />
    </Card>
  );
}

export function MappingsScreen() {
  const review = useMappingReview();
  return (
    <>
      <PageHeader
        title="Review mappings"
        description="Receipt articles we couldn't match to the Colruyt catalog with confidence. Matched products get nightly prices."
      />
      {review.isPending ? (
        <LoadingBlock rows={3} label="Loading mappings" />
      ) : review.isError ? (
        <ErrorBlock error={review.error} onRetry={() => void review.refetch()} />
      ) : review.data.length === 0 ? (
        <EmptyBlock>All products are mapped. Nothing to review.</EmptyBlock>
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {review.data.map((item) => (
            <ReviewCard key={item.product_id} item={item} />
          ))}
        </div>
      )}
    </>
  );
}
