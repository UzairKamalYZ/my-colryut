import { useMemo } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipProps,
} from "recharts";
import { date, eur } from "@/lib/format";
import type { ReceiptPrice, Snapshot } from "@/lib/types";

/**
 * Price over time: the shelf price from nightly snapshots and the list price paid on
 * receipts, on one € axis. Promo snapshots get a diamond marker in the promo colour
 * (shape + colour + legend entry, never colour alone).
 */

interface Point {
  t: number;
  day: string;
  shelf?: number;
  paid?: number;
  promo?: boolean;
}

const dayMs = (iso: string) => Date.parse(`${iso.slice(0, 10)}T00:00:00Z`);

export function buildSeries(snapshots: Snapshot[], receipts: ReceiptPrice[]): Point[] {
  const byDay = new Map<string, Point>();
  const at = (day: string) => {
    let p = byDay.get(day);
    if (!p) {
      p = { t: dayMs(day), day };
      byDay.set(day, p);
    }
    return p;
  };
  for (const s of snapshots) {
    const p = at(s.date);
    p.shelf = s.price_cents;
    p.promo = s.promo_active;
  }
  for (const r of receipts) at(r.date).paid = r.unit_price_cents;
  return [...byDay.values()].sort((a, b) => a.t - b.t);
}

interface DotProps {
  cx?: number;
  cy?: number;
  payload?: Point;
}

function ShelfDot({ cx, cy, payload }: DotProps) {
  if (cx == null || cy == null || !payload?.promo) return null;
  // 10px diamond with a 2px surface ring so it reads on top of the line.
  return (
    <path
      d={`M${cx},${cy - 6} L${cx + 6},${cy} L${cx},${cy + 6} L${cx - 6},${cy} Z`}
      fill="var(--chart-promo)"
      stroke="var(--card)"
      strokeWidth={2}
    />
  );
}

function ChartTooltip({ active, payload }: TooltipProps<number, string>) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload as Point;
  return (
    <div className="rounded-md border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-elegant">
      <p className="font-semibold">{date(p.day)}</p>
      {p.shelf != null ? (
        <p className="tabular">
          Shelf price {eur(p.shelf)}
          {p.promo ? <span className="font-semibold text-promo"> · promo</span> : null}
        </p>
      ) : null}
      {p.paid != null ? <p className="tabular">Paid on receipt {eur(p.paid)}</p> : null}
    </div>
  );
}

function Legend({ hasPromo }: { hasPromo: boolean }) {
  return (
    <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground" aria-label="Legend">
      <li className="flex items-center gap-1.5">
        <span aria-hidden="true" className="h-0.5 w-4 rounded bg-[var(--chart-shelf)]" /> Shelf price (crawl)
      </li>
      <li className="flex items-center gap-1.5">
        <span aria-hidden="true" className="size-2.5 rounded-full border-2 border-[var(--chart-paid)]" /> Paid (receipt)
      </li>
      {hasPromo ? (
        <li className="flex items-center gap-1.5">
          <span aria-hidden="true" className="size-2.5 rotate-45 bg-[var(--chart-promo)]" /> Promo
        </li>
      ) : null}
    </ul>
  );
}

export function PriceChart({
  snapshots,
  receipts,
  unitLabel,
}: {
  snapshots: Snapshot[];
  receipts: ReceiptPrice[];
  unitLabel: string;
}) {
  const data = useMemo(() => buildSeries(snapshots, receipts), [snapshots, receipts]);
  const hasPromo = snapshots.some((s) => s.promo_active);
  if (data.length === 0) {
    return <p className="text-sm text-muted-foreground">No price history yet.</p>;
  }
  const summary = `Price ${unitLabel} from ${date(data[0].day)} to ${date(data[data.length - 1].day)}, ${data.length} points${hasPromo ? ", with promo days marked" : ""}.`;

  return (
    <figure>
      <Legend hasPromo={hasPromo} />
      <div className="h-56 w-full md:h-72" role="img" aria-label={summary}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
            <XAxis
              dataKey="t"
              type="number"
              scale="time"
              domain={["dataMin", "dataMax"]}
              tickFormatter={(t: number) => date(new Date(t).toISOString())}
              tick={{ fill: "var(--chart-axis)", fontSize: 11 }}
              stroke="var(--chart-grid)"
              tickLine={false}
              minTickGap={24}
            />
            <YAxis
              tickFormatter={(c: number) => eur(c).replace(/[\s  ]?€/, "")}
              tick={{ fill: "var(--chart-axis)", fontSize: 11 }}
              stroke="var(--chart-grid)"
              tickLine={false}
              axisLine={false}
              width={44}
              domain={["auto", "auto"]}
            />
            <Tooltip content={<ChartTooltip />} cursor={{ stroke: "var(--chart-axis)", strokeDasharray: "3 3" }} />
            <Line
              type="stepAfter"
              dataKey="shelf"
              name="Shelf price"
              stroke="var(--chart-shelf)"
              strokeWidth={2}
              dot={<ShelfDot />}
              activeDot={{ r: 4 }}
              connectNulls
              isAnimationActive={false}
            />
            <Line
              type="linear"
              dataKey="paid"
              name="Paid"
              stroke="var(--chart-paid)"
              strokeWidth={2}
              strokeDasharray="4 3"
              dot={{ r: 4, fill: "var(--card)", stroke: "var(--chart-paid)", strokeWidth: 2 }}
              activeDot={{ r: 5 }}
              connectNulls
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-1 text-xs text-muted-foreground">€ {unitLabel}</figcaption>
      <details className="mt-2 text-sm">
        <summary className="cursor-pointer text-primary">Show the numbers</summary>
        <table className="mt-2 w-full text-left text-xs tabular">
          <thead className="text-muted-foreground">
            <tr>
              <th className="py-1 font-medium">Date</th>
              <th className="py-1 font-medium">Shelf</th>
              <th className="py-1 font-medium">Paid</th>
              <th className="py-1 font-medium">Promo</th>
            </tr>
          </thead>
          <tbody>
            {[...data].reverse().map((p) => (
              <tr key={p.day} className="border-t border-border">
                <td className="py-1">{date(p.day)}</td>
                <td className="py-1">{p.shelf != null ? eur(p.shelf) : ""}</td>
                <td className="py-1">{p.paid != null ? eur(p.paid) : ""}</td>
                <td className="py-1">{p.promo ? "Yes" : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
