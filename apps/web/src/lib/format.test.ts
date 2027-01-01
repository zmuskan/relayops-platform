import { expect, it } from "vitest";

import { dollars, duration, moment, money, timeLeft } from "./format";

it.each([
  [850_000, "₹8,500"],
  [12_345_678, "₹1,23,456.78"],
  [150, "₹1.50"],
  [0, "₹0"],
])("writes %i paise as %s", (paise, text) => {
  expect(money(paise)).toBe(text);
});

it("shows times in India, whatever the browser's zone", () => {
  expect(moment("2026-11-20T20:00:00Z")).toBe("21 Nov 2026, 01:30 IST");
});

it("shows midnight as 00, not 24", () => {
  expect(moment("2026-11-20T18:45:00Z")).toContain("00:15");
});

it.each([
  [null, "–"],
  [0.4, "<1 ms"],
  [999.6, "1.0 s"],
  [59_990, "1 min 0 s"],
  [119_800, "2 min 0 s"],
  [3_600_000, "1 h 0 min"],
])("writes %s ms as %s", (ms, text) => {
  expect(duration(ms)).toBe(text);
});

it("has no time left at the moment of expiry", () => {
  const at = "2027-01-01T10:00:00Z";
  const now = new Date(at).getTime();
  expect(timeLeft(at, now)).toBeNull();
  expect(timeLeft(at, now - 1)).toBe("under a minute");
  expect(timeLeft(at, now - 90 * 60_000)).toBe("1 h 30 min");
});

it("keeps small costs visible", () => {
  expect(dollars(42)).toBe("$0.000042");
  expect(dollars(0)).toBe("$0.0000");
});
