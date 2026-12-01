/**
 * Shared bits of the library patron pages in the public catalog: link style,
 * their addresses, and the record a patron was on when they went to sign in,
 * so the page the emailed link opens can take them back. Kept out of the
 * .tsx files so those export components only.
 */
import type { LibraryClosedDays, LibraryPatronIdentity } from '../../../lib/api/discoverLibraryPatron';
import { formatDayShort } from '@/lib/formatters';
import { WEEKDAY_NAMES, isoWeekday } from '../../../lib/libraryDates';
import { listOf, onDays, weekdaysPlural } from '../../../components/library/calendarText';

export const PATRON_LINK_CLASS =
  'text-bark hover:text-copper-dark underline underline-offset-2 rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

export const patronPath = (orgSlug: string, page: 'sign-in' | 'welcome' | 'requests') =>
  `/c/${orgSlug}/library/patron/${page}`;

const returnKey = (orgSlug: string) => `library-patron-return:${orgSlug}`;

/** Remember the catalog page to come back to after signing in. A
 * convenience only: storage may be unavailable, and then nothing is kept. */
export function rememberReturn(orgSlug: string, path: string): void {
  try {
    window.localStorage.setItem(returnKey(orgSlug), path);
  } catch {
    // Private windows and blocked storage: no way back is offered.
  }
}

/** The catalog page to go back to, if one was remembered and is in this
 * library's catalog; read once. */
export function takeReturn(orgSlug: string): string | null {
  try {
    const path = window.localStorage.getItem(returnKey(orgSlug));
    window.localStorage.removeItem(returnKey(orgSlug));
    return path && path.startsWith(`/c/${orgSlug}/library/`) ? path : null;
  } catch {
    return null;
  }
}

/** Why the patron can't request now, if they can't: said to them. */
export function cannotRequest(patron: LibraryPatronIdentity): string | null {
  if (!patron.registration_current) {
    return `Your registration ended on ${formatDayShort(patron.registration_ends)}. Ask the library to renew it, then you can request items again.`;
  }
  if (patron.blocked) {
    const until = patron.blocked_until ? ` until ${formatDayShort(patron.blocked_until)}` : '';
    return `You can't request items${until}. ${patron.block_message ?? 'Please contact the library.'}`;
  }
  return null;
}

/** "The library is closed on Sundays, and from Dec 24, 2026 to Jan 2, 2027
 * (Winter break)." Null when it is open every day ahead. */
export function closedDaysText(closed: LibraryClosedDays): string | null {
  const parts: string[] = [];
  if (closed.weekdays.length) parts.push(`on ${weekdaysPlural(closed.weekdays)}`);
  for (const c of closed.closures) parts.push(`${onDays(c.starts_on, c.ends_on)} (${c.name})`);
  return parts.length ? `The library is closed ${listOf(parts)}.` : null;
}

/** What a patron is told when they choose a closed day ("2026-12-25"), as
 * the server says it; null when the library is open then. */
export function closedOnMessage(closed: LibraryClosedDays, day: string): string | null {
  const closure = closed.closures.find((c) => c.starts_on <= day && day <= c.ends_on);
  if (closure) return `The library is closed on ${formatDayShort(day)} (${closure.name}). Choose another day.`;
  const weekday = isoWeekday(day);
  if (closed.weekdays.includes(weekday)) return `The library is closed on ${WEEKDAY_NAMES[weekday - 1]}s. Choose another day.`;
  return null;
}
