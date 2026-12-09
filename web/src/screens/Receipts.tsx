import { useId, useRef, useState, type DragEvent } from "react";
import { FileUp, Upload } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { EmptyBlock, ErrorBlock, LoadingBlock, PageHeader } from "@/components/page";
import { ReceiptStatusPill, UploadStatusPill } from "@/components/status";
import { useReceipt, useReceipts, useUploadReceipts } from "@/lib/queries";
import { dateTime, eur, qty, tripType, weekday } from "@/lib/format";
import { cn } from "@/lib/utils";

interface UploadRow {
  key: string;
  filename: string;
  status: string;
  reason: string | null;
}

function UploadZone() {
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [rows, setRows] = useState<UploadRow[]>([]);
  const upload = useUploadReceipts();

  const send = (files: File[]) => {
    if (!files.length) return;
    const batch = Date.now();
    const pending = files.map((f, i) => ({ key: `${batch}-${i}`, filename: f.name, status: "uploading", reason: null }));
    setRows((r) => [...pending, ...r]);
    upload.mutate(files, {
      onSuccess: (results) => {
        // The server answers one result per file, in order.
        setRows((r) =>
          r.map((row) => {
            const i = pending.findIndex((p) => p.key === row.key);
            if (i < 0) return row;
            const res = results[i];
            return res ? { ...row, status: res.status, reason: res.reason } : { ...row, status: "error", reason: "No result" };
          }),
        );
        const imported = results.filter((x) => x.status === "imported").length;
        toast.success(`${imported} of ${results.length} file${results.length === 1 ? "" : "s"} imported`);
      },
      onError: (err) => {
        const reason = err instanceof Error ? err.message : "Upload failed";
        setRows((r) => r.map((row) => (pending.some((p) => p.key === row.key) ? { ...row, status: "error", reason } : row)));
        toast.error("Upload failed");
      },
    });
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    send(Array.from(e.dataTransfer.files));
  };

  return (
    <Card className="mb-6">
      <CardContent className="p-4">
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={cn(
            "flex flex-col items-center justify-center gap-3 rounded-lg border-2 border-dashed p-6 text-center transition-colors",
            dragging ? "border-primary bg-brand-soft" : "border-border",
          )}
        >
          <FileUp aria-hidden="true" className="size-8 text-primary" />
          <div>
            <p className="font-semibold">Add receipts</p>
            <p className="text-sm text-muted-foreground">
              <span className="hidden md:inline">Drop Colruyt receipts (PDF or photo) here, or </span>pick one or more files.
            </p>
          </div>
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            accept="application/pdf,.pdf,image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp"
            multiple
            className="sr-only"
            onChange={(e) => {
              send(Array.from(e.target.files ?? []));
              e.target.value = "";
            }}
          />
          <Button onClick={() => inputRef.current?.click()} disabled={upload.isPending}>
            <Upload aria-hidden="true" /> Choose PDFs or photos
          </Button>
          <p className="max-w-md text-xs text-muted-foreground">
            Photo tips: receipt flat on a dark surface, whole receipt in the picture, no flash. Photos take
            about 15 seconds each to read.
          </p>
        </div>
        {rows.length ? (
          <ul className="mt-4 divide-y divide-border" aria-live="polite" aria-label="Upload results">
            {rows.map((r) => (
              <li key={r.key} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <span className="min-w-0 break-all font-medium">{r.filename}</span>
                <span className="flex items-center gap-2">
                  {r.reason ? <span className="text-xs text-muted-foreground">{r.reason}</span> : null}
                  <UploadStatusPill status={r.status} />
                </span>
              </li>
            ))}
          </ul>
        ) : null}
      </CardContent>
    </Card>
  );
}

function ReceiptDialog({ id, onClose }: { id: number | null; onClose: () => void }) {
  const q = useReceipt(id);
  return (
    <Dialog open={id !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] overflow-y-auto rounded-xl">
        <DialogHeader>
          <DialogTitle className="font-display">
            {q.data ? `${weekday(q.data.receipt.purchased_at)} ${dateTime(q.data.receipt.purchased_at)}` : "Receipt"}
          </DialogTitle>
          <DialogDescription>
            {q.data ? `${q.data.receipt.store_name} · ${eur(q.data.receipt.paid_cents)}` : "Loading…"}
          </DialogDescription>
        </DialogHeader>
        {q.isPending ? (
          <LoadingBlock rows={2} />
        ) : q.isError ? (
          <ErrorBlock error={q.error} />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Item</TableHead>
                <TableHead className="text-right">Qty</TableHead>
                <TableHead className="text-right">Amount</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {q.data.lines.map((l, i) => (
                <TableRow key={`${l.article_no}-${i}`}>
                  <TableCell>
                    <span className="block">{l.raw_label}</span>
                    <span className="text-xs text-muted-foreground tabular">
                      {l.article_no} · {eur(l.unit_price_cents)}
                      {l.is_weighed ? "/kg" : ""}
                      {l.bulk_discount_cents ? ` · bulk −${eur(l.bulk_discount_cents)}` : ""}
                      {l.xtra_discount_cents ? ` · Xtra ${eur(l.xtra_discount_cents)}` : ""}
                    </span>
                  </TableCell>
                  <TableCell className="text-right tabular">{qty(l.qty, l.is_weighed ? "kg" : "pc")}</TableCell>
                  <TableCell className="text-right tabular">{eur(l.amount_cents)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </DialogContent>
    </Dialog>
  );
}

export function ReceiptsScreen() {
  const receipts = useReceipts();
  const [openId, setOpenId] = useState<number | null>(null);
  return (
    <>
      <PageHeader title="Receipts" description="Imported Colruyt receipts. Add new ones as PDF." />
      <UploadZone />
      {receipts.isPending ? (
        <LoadingBlock rows={4} label="Loading receipts" />
      ) : receipts.isError ? (
        <ErrorBlock error={receipts.error} onRetry={() => void receipts.refetch()} />
      ) : receipts.data.length === 0 ? (
        <EmptyBlock>No receipts yet. Add your first PDF above.</EmptyBlock>
      ) : (
        <Card>
          <ul className="divide-y divide-border">
            {receipts.data.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  onClick={() => setOpenId(r.id)}
                  className="flex w-full cursor-pointer items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-surface"
                  aria-label={`Receipt of ${dateTime(r.purchased_at)}, ${eur(r.paid_cents)}, show lines`}
                >
                  <div className="min-w-0 flex-1">
                    <p className="font-medium">
                      {weekday(r.purchased_at, "short")} {dateTime(r.purchased_at)}
                    </p>
                    <p className="truncate text-xs text-muted-foreground">
                      {r.store_name} · {tripType(r.trip_type)} · {r.lines} lines
                    </p>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-1">
                    <span className="font-semibold tabular">{eur(r.paid_cents)}</span>
                    <ReceiptStatusPill status={r.status} />
                  </div>
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <ReceiptDialog id={openId} onClose={() => setOpenId(null)} />
    </>
  );
}
