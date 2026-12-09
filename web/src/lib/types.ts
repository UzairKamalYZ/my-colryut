/**
 * DTOs for the colruyt-intel HTTP API, as defined in the plan's contract table
 * (docs/superpowers/plans/2026-12-08-phases4-8.md, "HTTP API").
 *
 * Money is always integer cents; dates are ISO `YYYY-MM-DD`; timestamps are UTC ISO
 * with seconds, except `purchased_at`, which is naive local time.
 */

export type IsoDate = string;
export type IsoDateTime = string;

export type Cadence = "weekly" | "biweekly" | "monthly" | "irregular" | "one-off";
export type TripType = "big_weekly" | "biweekly" | "top_up";
export type Confidence = "high" | "medium" | "low";
export type AdviceKind = "buy_now" | "delay" | "bulk";
export type PriceUnit = "pc" | "kg";
/** `review` is what /api/mappings/review reports for low-confidence `auto` mappings. */
export type MappingStatus = "auto" | "confirmed" | "review" | "unmatched" | "ignored";

export interface NextTrip {
  date: IsoDate;
  trip_type: TripType | string;
  reason: string;
  item_count: number;
  total_cents: number;
}

export interface CrawlSummary {
  started_at: IsoDateTime;
  finished_at: IsoDateTime | null;
  status: string;
}

export interface Summary {
  next_trip: NextTrip;
  this_week_cents: number;
  last_week_cents: number;
  /** Next trip total minus this week's spend. */
  diff_cents: number;
  /** Percentage points (3.1 means 3.1 %); null when this week's spend is zero. */
  diff_pct: number | null;
  price_effect_cents: number;
  advice_counts: Record<AdviceKind, number>;
  last_crawl: CrawlSummary | null;
  prices_from: "crawl" | "receipt" | "mixed";
}

export interface BasketItem {
  product_id: number;
  name: string;
  qty: number;
  unit: PriceUnit;
  unit_price_cents: number | null;
  cost_cents: number | null;
  price_source: string;
  reason: string;
}

export interface Basket {
  next_trip: NextTrip;
  items: BasketItem[];
  total_cents: number;
}

export interface Advice {
  kind: AdviceKind;
  product_id: number;
  name: string;
  reason: string;
  saving_cents: number;
  confidence: Confidence;
  detail: Record<string, unknown>;
}

export interface ProductRow {
  id: number;
  article_no: string;
  name: string;
  cadence: Cadence | string;
  trips: number;
  last_bought: IsoDate | null;
  runs_out_on: IsoDate | null;
  price_cents: number | null;
  unit: PriceUnit | string | null;
  promo_active: boolean;
  mapping: MappingStatus | string;
}

export interface ProductInfo extends ProductRow {
  category: string | null;
  content: string | null;
  image_url: string | null;
  mapping_status: MappingStatus | string;
  mapping_confidence: number | null;
}

export interface Pattern {
  cadence: Cadence | string;
  trips: number;
  median_interval_days: number | null;
  iqr_days: number | null;
  typical_qty: number | null;
  typical_weekday?: number | null;
  units_per_day: number | null;
  last_bought: IsoDate | null;
  runs_out_on: IsoDate | null;
  /** Free-form JSON from the pattern model; `summary` is shown when present. */
  explanation: Record<string, unknown> | string | null;
}

export interface ReceiptPrice {
  date: IsoDate;
  unit_price_cents: number;
  qty: number;
}

export interface Snapshot {
  date: IsoDate;
  price_cents: number;
  unit_price_cents: number | null;
  promo_active: boolean;
}

export interface PriceChange {
  date: IsoDate;
  field: "price" | "promo" | string;
  old_value: string | null;
  new_value: string | null;
  delta_cents: number | null;
  delta_pct: number | null;
}

export interface ProductDetail {
  product: ProductInfo;
  pattern: Pattern | null;
  receipt_prices: ReceiptPrice[];
  snapshots: Snapshot[];
  changes: PriceChange[];
}

export interface ReceiptRow {
  id: number;
  purchased_at: string;
  store_name: string;
  paid_cents: number;
  lines: number;
  status: "ok" | "mismatch" | string;
  trip_type: TripType | string;
}

export interface ReceiptLine {
  article_no: string;
  raw_label: string;
  qty: number;
  is_weighed: boolean;
  unit_price_cents: number;
  amount_cents: number;
  bulk_discount_cents: number;
  xtra_discount_cents: number;
}

export interface ReceiptDetail {
  receipt: ReceiptRow;
  lines: ReceiptLine[];
}

export type UploadStatus = "imported" | "duplicate" | "mismatch" | "failed";

export interface UploadResult {
  filename: string;
  status: UploadStatus | string;
  reason: string | null;
  receipt_id: number | null;
}

export interface MappingReviewItem {
  product_id: number;
  article_no: string;
  name: string;
  status: "review" | "unmatched";
  confidence: number | null;
  technical_article_no: string | null;
  catalog_name: string | null;
}

export interface MappingCandidate {
  technical_article_no: string;
  name: string;
  content: string | null;
  price_cents: number | null;
}

export type MappingAction =
  | { action: "confirm" }
  | { action: "ignore" }
  | { action: "set"; technical_article_no: string; name?: string | null; content?: string | null };

export interface CrawlRun {
  id: number;
  started_at: IsoDateTime;
  finished_at: IsoDateTime | null;
  status: string;
  trigger: string;
  products_ok: number;
  products_failed: number;
  blocked: boolean | number;
  error: string | null;
}

export interface Backoff {
  blocked_until: IsoDateTime;
  level: number;
}

export interface CrawlerStatus {
  runs: CrawlRun[];
  backoff: Backoff | null;
  next_run_at: IsoDateTime | null;
  run_now_pending: boolean;
}

export interface Ok {
  ok: true;
}
