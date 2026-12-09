import { date, dateTime, dayLabel, eur, eurDelta, pct, qty, weekday } from "./format";

// Intl fr-BE uses narrow/no-break spaces; normalise them so the assertions stay readable.
const norm = (s: string) => s.replace(/[  ]/g, " ");

describe("eur", () => {
  it("formats cents with Intl fr-BE", () => {
    expect(eur(10430)).toBe(
      new Intl.NumberFormat("fr-BE", { style: "currency", currency: "EUR" }).format(104.3),
    );
    expect(norm(eur(10430))).toBe("104,30 €");
  });

  it("groups thousands and handles zero and negatives", () => {
    expect(norm(eur(123456))).toBe("1 234,56 €");
    expect(norm(eur(0))).toBe("0,00 €");
    expect(norm(eur(-140))).toBe("-1,40 €");
  });

  it("shows a dash for missing values", () => {
    expect(eur(null)).toBe("—");
    expect(eur(undefined)).toBe("—");
  });
});

describe("eurDelta", () => {
  it("always carries a sign", () => {
    expect(norm(eurDelta(312))).toBe("+3,12 €");
    expect(norm(eurDelta(-140))).toBe("−1,40 €");
    expect(norm(eurDelta(0))).toBe("±0,00 €");
  });
});

describe("pct", () => {
  it("formats percentage points with one decimal in fr-BE", () => {
    expect(norm(pct(3.08))).toBe("3,1 %");
    expect(norm(pct(-12.94, { signed: true }))).toBe("−12,9 %");
    expect(norm(pct(7.7, { signed: true }))).toBe("+7,7 %");
  });

  it("shows a dash for null", () => {
    expect(pct(null)).toBe("—");
  });
});

describe("dates", () => {
  it("formats ISO dates as dd/MM without timezone drift", () => {
    expect(date("2026-12-11")).toBe("11/12");
    expect(date("2026-01-05")).toBe("05/01");
    expect(date(null)).toBe("—");
  });

  it("names weekdays in English", () => {
    expect(weekday("2026-12-11")).toBe("Friday");
    expect(weekday("2026-12-11", "short")).toBe("Fri");
    expect(dayLabel("2026-12-11")).toBe("Fri 11/12");
  });

  it("shows UTC timestamps in Brussels time", () => {
    expect(dateTime("2026-12-08T02:00:05+00:00")).toBe("08/12 03:00");
    expect(dateTime("2026-07-01T22:30:00+00:00")).toBe("02/07 00:30");
  });

  it("accepts naive local times (receipts)", () => {
    expect(dateTime("2026-12-04T17:46:00")).toBe("04/12 17:46");
  });
});

describe("qty", () => {
  it("shows kg with a comma and pieces as a count", () => {
    expect(norm(qty(1.4, "kg"))).toBe("1,4 kg");
    expect(qty(12, "pc")).toBe("12×");
  });
});
