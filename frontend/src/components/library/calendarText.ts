/**
 * The library's calendar in desk words, and the month view's weeks. Kept
 * out of the .tsx files so those export components only.
 */
import { formatDayShort } from '@/lib/formatters';
import { WEEKDAY_NAMES, isoWeekday, monthOf, addDays } from '../../lib/libraryDates';

/** "a", "a and b", "a, b and c". */
export function listOf(parts: string[]): string {
  if (parts.length <= 1) return parts[0] ?? '';
  return `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
}

/** "Saturdays and Sundays" for [6, 7]. */
export const weekdaysPlural = (days: number[]) => listOf([...days].sort((a, b) => a - b).map((n) => `${WEEKDAY_NAMES[n - 1]}s`));

/** "Closed on Saturdays and Sundays", or "Open every day of the week". */
export function closedWeekdaysText(days: number[]): string {
  return days.length ? `Closed on ${weekdaysPlural(days)}` : 'Open every day of the week';
}

/** "Dec 25, 2026", or "Dec 24, 2026 – Jan 2, 2027". */
export function dayRange(start: string, end: string): string {
  return start === end ? formatDayShort(start) : `${formatDayShort(start)} – ${formatDayShort(end)}`;
}

/** "on Dec 25, 2026" or "from Dec 24, 2026 to Jan 2, 2027". */
export function onDays(start: string, end: string): string {
  return start === end ? `on ${formatDayShort(start)}` : `from ${formatDayShort(start)} to ${formatDayShort(end)}`;
}

/** The weeks of the month `day` falls in, Monday first; days of other
 * months are null. */
export function monthWeeks(day: string): { start: string; end: string; weeks: (string | null)[][] } {
  const { start, end } = monthOf(day);
  const cells: (string | null)[] = Array.from({ length: isoWeekday(start) - 1 }, () => null);
  for (let d = start; d <= end; d = addDays(d, 1)) cells.push(d);
  while (cells.length % 7) cells.push(null);
  const weeks: (string | null)[][] = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return { start, end, weeks };
}
