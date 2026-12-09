/**
 * Display formatting. Money uses Intl `fr-BE` (e.g. `1 234,56 €`) and we keep Intl's
 * output as-is. Dates are `dd/MM`; weekday names are English; timestamps are shown in
 * Europe/Brussels time.
 */

const DASH = "—";
const MINUS = "−";
const TZ = "Europe/Brussels";

const money = new Intl.NumberFormat("fr-BE", { style: "currency", currency: "EUR" });
const percent = new Intl.NumberFormat("fr-BE", {
  style: "percent",
  minimumFractionDigits: 0,
  maximumFractionDigits: 1,
});
const decimal = new Intl.NumberFormat("fr-BE", { maximumFractionDigits: 3 });

/** Integer cents → `104,30 €`. */
export function eur(cents: number | null | undefined): string {
  if (cents == null || Number.isNaN(cents)) return DASH;
  return money.format(cents / 100);
}

/** Signed difference: `+3,12 €`, `−1,40 €`, `±0,00 €`. */
export function eurDelta(cents: number | null | undefined): string {
  if (cents == null || Number.isNaN(cents)) return DASH;
  const sign = cents > 0 ? "+" : cents < 0 ? MINUS : "±";
  return sign + money.format(Math.abs(cents) / 100);
}

/** Percentage points (3.1 means 3.1 %) → `3,1 %`; `signed` adds `+`/`−`. */
export function pct(
  points: number | null | undefined,
  { signed = false }: { signed?: boolean } = {},
): string {
  if (points == null || Number.isNaN(points)) return DASH;
  const body = percent.format(Math.abs(points) / 100);
  if (!signed) return points < 0 ? MINUS + body : body;
  return (points > 0 ? "+" : points < 0 ? MINUS : "±") + body;
}

function parseIsoDate(iso: string): { y: number; m: number; d: number } {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return { y, m, d };
}

/** `2026-12-11` → `11/12`. */
export function date(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const { m, d } = parseIsoDate(iso);
  return `${String(d).padStart(2, "0")}/${String(m).padStart(2, "0")}`;
}

/** `2026-12-11` → `Friday` (or `Fri`). */
export function weekday(iso: string, style: "long" | "short" = "long"): string {
  const { y, m, d } = parseIsoDate(iso);
  return new Intl.DateTimeFormat("en-GB", { weekday: style, timeZone: "UTC" }).format(
    new Date(Date.UTC(y, m - 1, d)),
  );
}

/** `2026-12-11` → `Fri 11/12`. */
export function dayLabel(iso: string | null | undefined): string {
  if (!iso) return DASH;
  return `${weekday(iso, "short")} ${date(iso)}`;
}

const brussels = new Intl.DateTimeFormat("en-GB", {
  timeZone: TZ,
  day: "2-digit",
  month: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

/**
 * Timestamp → `08/12 03:00`. UTC/offset timestamps are converted to Brussels time;
 * naive local times (receipt `purchased_at`) are shown as written.
 */
export function dateTime(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(iso);
  if (!hasZone) return `${date(iso)} ${iso.slice(11, 16)}`;
  const parts = Object.fromEntries(
    brussels.formatToParts(new Date(iso)).map((p) => [p.type, p.value]),
  );
  return `${parts.day}/${parts.month} ${parts.hour}:${parts.minute}`;
}

/** Quantity with its unit: `1,4 kg` or `12×`. */
export function qty(value: number, unit: string | null | undefined): string {
  if (unit === "kg") return `${decimal.format(value)} kg`;
  return `${decimal.format(value)}×`;
}

const TRIP_LABELS: Record<string, string> = {
  big_weekly: "Big weekly",
  biweekly: "Biweekly",
  top_up: "Top-up",
};

export function tripType(type: string): string {
  return TRIP_LABELS[type] ?? type.replace(/_/g, " ");
}

export function capitalize(s: string): string {
  return s ? s[0].toUpperCase() + s.slice(1) : s;
}
