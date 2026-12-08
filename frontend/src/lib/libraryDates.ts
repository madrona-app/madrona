/**
 * Calendar days as the Library API sends them ("2026-12-01": no time, no
 * zone), counted the way the backend counts them (services/library_patrons.py).
 */
import { formatDayShort, formatTime } from './formatters';

/** Today as "2026-12-01", in the browser's own day. */
export function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** The same day `months` later, or the month's last day if it is shorter:
 * 31 January plus one month is 28 (or 29) February. */
export function addMonths(day: string, months: number): string {
  const [y, m, d] = day.split('-').map(Number);
  const index = m - 1 + months;
  const year = y + Math.floor(index / 12);
  const month = (index % 12) + 1;
  const last = new Date(year, month, 0).getDate();
  return `${year}-${String(month).padStart(2, '0')}-${String(Math.min(d, last)).padStart(2, '0')}`;
}

const asDay = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

/** The first and last day of the month `day` falls in, or of the month
 * `offset` months away from it (-1: the month before). */
export function monthOf(day: string, offset = 0): { start: string; end: string } {
  const [y, m] = day.split('-').map(Number);
  const first = new Date(y, m - 1 + offset, 1);
  return { start: asDay(first), end: asDay(new Date(first.getFullYear(), first.getMonth() + 1, 0)) };
}

/** The first and last day of the year `day` falls in, or `offset` years away. */
export function yearOf(day: string, offset = 0): { start: string; end: string } {
  const year = Number(day.slice(0, 4)) + offset;
  return { start: `${year}-01-01`, end: `${year}-12-31` };
}

/** "2026-11" as "November 2026", in the reader's language. */
export function formatMonth(month: string, locale?: string): string {
  const [y, m] = month.split('-').map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString(locale, { month: 'long', year: 'numeric' });
}

/** Days of the week by ISO number: Monday 1 to Sunday 7 (index n - 1). */
export const WEEKDAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'] as const;

/** The ISO day of the week of "2026-12-01": Monday 1 to Sunday 7. */
export function isoWeekday(day: string): number {
  const [y, m, d] = day.split('-').map(Number);
  const weekday = new Date(y, m - 1, d).getDay();
  return weekday === 0 ? 7 : weekday;
}

/** The day `days` after (or before) "2026-12-01". */
export function addDays(day: string, days: number): string {
  const [y, m, d] = day.split('-').map(Number);
  return asDay(new Date(y, m - 1, d + days));
}

/** Whole days from one day to another ("2026-12-01" to "2026-12-03": 2). */
export function daysBetween(from: string, to: string): number {
  const [y1, m1, d1] = from.split('-').map(Number);
  const [y2, m2, d2] = to.split('-').map(Number);
  return Math.round((Date.UTC(y2, m2 - 1, d2) - Date.UTC(y1, m1 - 1, d1)) / 86_400_000);
}

/** When a loan is due: "Dec 15, 2026", or "Dec 15, 2026 at 3:00 PM" for one
 * counted in hours. In the library's own time, as the server gives it
 * ("2026-12-15", "15:00"). */
export function dueText(dueOn: string, dueTime: string | null | undefined): string {
  if (!dueTime) return formatDayShort(dueOn);
  const [h, m] = dueTime.split(':').map(Number);
  return `${formatDayShort(dueOn)} at ${formatTime(new Date(2000, 0, 1, h, m))}`;
}
