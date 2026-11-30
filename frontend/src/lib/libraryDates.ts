/**
 * Calendar days as the Library API sends them ("2026-12-01": no time, no
 * zone), counted the way the backend counts them (services/library_patrons.py).
 */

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
