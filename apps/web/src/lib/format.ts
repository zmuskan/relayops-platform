const RUPEES = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});
const COUNT = new Intl.NumberFormat("en-IN");
const MOMENT = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
const DAY = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  day: "numeric",
  month: "short",
  year: "numeric",
});
const CLOCK = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

/** Paise are whole numbers; the division happens only here, for display. */
export function money(paise: number): string {
  const rupees = RUPEES.format(paise / 100);
  return paise % 100 === 0 ? rupees : RUPEES.format(paise / 100).replace(/\.(\d)$/, ".$10");
}

export const count = (value: number): string => COUNT.format(value);
export const moment = (iso: string): string => `${MOMENT.format(new Date(iso))} IST`;
export const day = (iso: string): string => DAY.format(new Date(iso));
export const clock = (iso: string): string => CLOCK.format(new Date(iso));
export const percent = (share: number, digits = 1): string => `${(share * 100).toFixed(digits)}%`;

/** Rounds before it picks the unit, so that nothing reads "60 s". */
export function duration(ms: number | null): string {
  if (ms === null) return "–";
  const whole = Math.round(ms);
  if (whole === 0) return "<1 ms";
  if (whole < 1_000) return `${whole} ms`;
  const tenths = Math.round(whole / 100);
  if (tenths < 600) return `${(tenths / 10).toFixed(1)} s`;
  const seconds = Math.round(whole / 1_000);
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ${seconds % 60} s`;
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? `${hours} h ${minutes % 60} min` : `${Math.round(hours / 24)} days`;
}

/** Time left before `iso`, or null once it has passed. */
export function timeLeft(iso: string, now: number): string | null {
  const ms = new Date(iso).getTime() - now;
  if (ms <= 0) return null;
  const minutes = Math.floor(ms / 60_000);
  if (minutes < 1) return "under a minute";
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export function dollars(micros: number): string {
  return `$${(micros / 1_000_000).toFixed(micros < 10_000 && micros > 0 ? 6 : 4)}`;
}
