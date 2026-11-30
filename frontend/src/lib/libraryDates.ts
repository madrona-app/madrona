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
