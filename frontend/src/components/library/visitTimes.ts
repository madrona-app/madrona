/**
 * Times in the sign-in register: how long a visit lasted, and the moment a
 * reader left, from a day and a clock time typed at the desk. Kept out of the
 * .tsx files so those export components only.
 */
import { formatNumber } from '@/lib/formatters';

/** Whole minutes from ``from`` to ``to`` (ISO times). */
export function minutesBetween(from: string, to: string): number {
  return Math.max(0, Math.round((new Date(to).getTime() - new Date(from).getTime()) / 60000));
}

/** "45 min", "2 h", "1 h 20 min". */
export function formatDuration(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (h === 0) return `${formatNumber(m)} min`;
  return m === 0 ? `${formatNumber(h)} h` : `${formatNumber(h)} h ${formatNumber(m)} min`;
}

/** The ISO moment for ``day`` (YYYY-MM-DD) at ``time`` (HH:MM) on this
 * computer's clock, which is the reading room's. */
export function localMoment(day: string, time: string): string {
  return new Date(`${day}T${time}`).toISOString();
}

/** The local calendar day (YYYY-MM-DD) of an ISO time. */
export function localDay(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** ``iso`` is later than this moment. */
export function hasNotHappened(iso: string): boolean {
  return new Date(iso).getTime() > Date.now();
}
