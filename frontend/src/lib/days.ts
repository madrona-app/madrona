/**
 * Calendar days and local times.
 *
 * The server sends most dates as a plain day ("2026-12-01"): no time and no
 * zone. `new Date("2026-12-01")` reads that as midnight in Greenwich, which is
 * still the evening of 30 November anywhere in the Americas, so a screen that
 * formats it shows the day before. Read every date through `toLocalDate`.
 */

const PLAIN_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;
const MS_PER_DAY = 86_400_000;

const pad = (n: number) => String(n).padStart(2, '0');

/** A date from the server: a plain day is that day here; a time is that moment. */
export function toLocalDate(value: string | number | Date): Date {
  const m = typeof value === 'string' ? PLAIN_DAY.exec(value) : null;
  if (m) return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return value instanceof Date ? value : new Date(value);
}

/** The day a date or time falls on here, as "2026-12-01". '' for no date. */
export function localDay(value: string | Date | null | undefined): string {
  if (!value) return '';
  const d = toLocalDate(value);
  if (Number.isNaN(d.getTime())) return '';
  return `${String(d.getFullYear()).padStart(4, '0')}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** Today as "2026-12-01", in the browser's own day. */
export function today(): string {
  return localDay(new Date());
}

/** Whole days from today to a date: 0 today, 1 tomorrow, -1 yesterday. */
export function daysUntil(value: string | Date): number {
  const d = toLocalDate(value);
  const now = new Date();
  return Math.round(
    (Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) -
      Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())) / MS_PER_DAY,
  );
}

/** Whether a day is over. Something due or expiring today is not past yet. */
export function isPastDay(value: string | Date | null | undefined): boolean {
  return !!value && daysUntil(value) < 0;
}

/** A moment from the server, as a date-and-time input shows it (local time). */
export function toLocalInput(value: string | Date | null | undefined): string {
  if (!value) return '';
  const d = toLocalDate(value);
  if (Number.isNaN(d.getTime())) return '';
  return `${localDay(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** What a date-and-time input holds, as the moment to send. null when empty. */
export function fromLocalInput(value: string | null | undefined): string | null {
  if (!value) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}
