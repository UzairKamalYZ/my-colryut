import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Info,
  Loader2,
  type LucideIcon,
  Package,
  ShoppingCart,
  SignalHigh,
  SignalLow,
  SignalMedium,
  Tag,
  XCircle,
} from "lucide-react";
import { cn } from "@/lib/utils";
import type { AdviceKind, Confidence } from "@/lib/types";

export type Tone = "success" | "warning" | "danger" | "info" | "neutral" | "promo";

const TONE_CLASS: Record<Tone, string> = {
  success: "text-success border-success/30 bg-success/10",
  warning: "text-warning border-warning/30 bg-warning/10",
  danger: "text-danger border-danger/30 bg-danger/10",
  promo: "text-promo border-promo/30 bg-promo/10",
  info: "text-primary border-primary/30 bg-primary/10",
  neutral: "text-muted-foreground border-border bg-muted",
};

interface StatusPillProps {
  tone: Tone;
  icon: LucideIcon;
  label: string;
  className?: string;
  /** Extra text for screen readers when the visible label is terse. */
  srLabel?: string;
  spin?: boolean;
}

/** A status chip: colour is never the only signal — it always has an icon and text. */
export function StatusPill({ tone, icon: Icon, label, className, srLabel, spin }: StatusPillProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-md border px-2 py-0.5 text-xs font-semibold",
        TONE_CLASS[tone],
        className,
      )}
    >
      <Icon aria-hidden="true" className={cn("size-3.5 shrink-0", spin && "animate-spin")} />
      {label}
      {srLabel ? <span className="sr-only"> {srLabel}</span> : null}
    </span>
  );
}

export const ADVICE_META: Record<AdviceKind, { label: string; icon: LucideIcon; tone: Tone; blurb: string }> = {
  buy_now: { label: "Buy now", icon: ShoppingCart, tone: "success", blurb: "Promo or price drop: stock up this trip." },
  delay: { label: "Delay", icon: Clock, tone: "warning", blurb: "Price went up and you still have some at home." },
  bulk: { label: "Bulk", icon: Package, tone: "info", blurb: "A bigger pack is cheaper per unit and you'll use it up." },
};

export function AdviceKindPill({ kind }: { kind: AdviceKind }) {
  const m = ADVICE_META[kind];
  return <StatusPill tone={m.tone} icon={m.icon} label={m.label} />;
}

const CONFIDENCE: Record<Confidence, { icon: LucideIcon; label: string }> = {
  high: { icon: SignalHigh, label: "High confidence" },
  medium: { icon: SignalMedium, label: "Medium confidence" },
  low: { icon: SignalLow, label: "Low confidence" },
};

export function ConfidencePill({ confidence }: { confidence: Confidence }) {
  const c = CONFIDENCE[confidence] ?? CONFIDENCE.low;
  return <StatusPill tone="neutral" icon={c.icon} label={c.label} />;
}

export function PromoPill({ label = "Promo" }: { label?: string }) {
  return <StatusPill tone="promo" icon={Tag} label={label} />;
}

/** Crawl run / last-crawl status. Unknown values fall back to a neutral chip. */
export function CrawlStatusPill({ status, blocked }: { status: string; blocked?: boolean }) {
  if (blocked || status === "blocked") return <StatusPill tone="danger" icon={XCircle} label="Blocked" />;
  switch (status) {
    case "ok":
    case "success":
      return <StatusPill tone="success" icon={CheckCircle2} label="OK" />;
    case "running":
      return <StatusPill tone="info" icon={Loader2} label="Running" spin />;
    case "stopped":
      return <StatusPill tone="warning" icon={AlertTriangle} label="Stopped" />;
    case "error":
    case "failed":
      return <StatusPill tone="danger" icon={XCircle} label="Failed" />;
    default:
      return <StatusPill tone="neutral" icon={Info} label={status} />;
  }
}

export function ReceiptStatusPill({ status }: { status: string }) {
  if (status === "ok") return <StatusPill tone="success" icon={CheckCircle2} label="Balanced" />;
  if (status === "mismatch")
    return <StatusPill tone="warning" icon={AlertTriangle} label="Mismatch" srLabel="lines don't add up to the total" />;
  return <StatusPill tone="neutral" icon={Info} label={status} />;
}

export function UploadStatusPill({ status }: { status: string }) {
  switch (status) {
    case "imported":
      return <StatusPill tone="success" icon={CheckCircle2} label="Imported" />;
    case "duplicate":
      return <StatusPill tone="neutral" icon={Info} label="Already imported" />;
    case "uploading":
      return <StatusPill tone="info" icon={Loader2} label="Uploading" spin />;
    case "mismatch":
      return <StatusPill tone="warning" icon={AlertTriangle} label="Imported, check it" srLabel="lines don't add up to the total" />;
    case "failed":
    case "error":
      return <StatusPill tone="danger" icon={XCircle} label="Failed" />;
    default:
      return <StatusPill tone="danger" icon={XCircle} label={status} />;
  }
}

export function MappingStatusPill({ status }: { status: string }) {
  switch (status) {
    case "confirmed":
      return <StatusPill tone="success" icon={CheckCircle2} label="Confirmed" />;
    case "auto":
      return <StatusPill tone="info" icon={CheckCircle2} label="Auto-matched" />;
    case "review":
      return <StatusPill tone="warning" icon={AlertTriangle} label="Needs review" />;
    case "unmatched":
      return <StatusPill tone="danger" icon={XCircle} label="Unmatched" />;
    case "ignored":
      return <StatusPill tone="neutral" icon={Info} label="Ignored" />;
    default:
      return <StatusPill tone="neutral" icon={Info} label={status} />;
  }
}
