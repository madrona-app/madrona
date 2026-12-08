/**
 * Shared bits of the library patron pages in the public catalog: link style,
 * their addresses, and the search or record a patron was on when they went to
 * sign in, so the page the emailed link opens can take them back. Kept out of
 * the .tsx files so those export components only.
 */
import type { LibraryClosedDays, LibraryPatronFeatures, LibraryPatronIdentity } from '../../../lib/api/discoverLibraryPatron';
import { formatDayShort } from '@/lib/formatters';
import { WEEKDAY_NAMES, isoWeekday } from '../../../lib/libraryDates';
import { listOf, onDays, weekdaysPlural } from '../../../components/library/calendarText';

export const PATRON_LINK_CLASS =
  'text-copper-dark hover:text-ink underline underline-offset-2 rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

export const patronPath = (orgSlug: string, page: 'sign-in' | 'welcome' | 'account') =>
  `/c/${orgSlug}/library/patron/${page}`;

const returnKey = (orgSlug: string) => `library-patron-return:${orgSlug}`;
/** How long a page is worth coming back to: one left longer ago isn't what
 * someone signing in now was looking at. */
const RETURN_KEPT_MS = 60 * 60 * 1000;

/** Remember the catalog page to come back to after signing in. A
 * convenience only: storage may be unavailable, and then nothing is kept. */
export function rememberReturn(orgSlug: string, path: string): void {
  try {
    window.localStorage.setItem(returnKey(orgSlug), JSON.stringify({ path, at: Date.now() }));
  } catch {
    // Private windows and blocked storage: no way back is offered.
  }
}

/** The catalog page to go back to, if one was remembered lately and is a
 * search or a record in this library's catalog; read once. */
export function takeReturn(orgSlug: string): string | null {
  try {
    const kept = window.localStorage.getItem(returnKey(orgSlug));
    window.localStorage.removeItem(returnKey(orgSlug));
    const { path, at } = JSON.parse(kept ?? '{}') as { path?: unknown; at?: unknown };
    if (typeof path !== 'string' || typeof at !== 'number' || Date.now() - at > RETURN_KEPT_MS) return null;
    const catalog = `/c/${orgSlug}/library`;
    return path.startsWith(`${catalog}/`) || path.startsWith(`${catalog}?`) ? path : null;
  } catch {
    return null;
  }
}

/** Why the patron can't ``doing`` now ("request items", "renew loans or
 * place holds"), if they can't: said to them. */
export function cannotRequest(patron: LibraryPatronIdentity, doing = 'request items'): string | null {
  if (!patron.registration_current) {
    return `Your registration ended on ${formatDayShort(patron.registration_ends)}. Ask the library to renew it, then you can ${doing} again.`;
  }
  if (patron.blocked) {
    const until = patron.blocked_until ? ` until ${formatDayShort(patron.blocked_until)}` : '';
    return `You can't ${doing}${until}. ${patron.block_message ?? 'Please contact the library.'}`;
  }
  return null;
}

/** What a signed-in patron may do, as said in a sentence: "renew loans,
 * place holds or request items". Empty when nothing. */
export function patronDoings(features: LibraryPatronFeatures): string {
  const doings = [
    features.renewals && 'renew loans',
    features.holds && 'place holds',
    features.requests && 'request items',
  ].filter((d): d is string => !!d);
  if (doings.length <= 1) return doings[0] ?? '';
  return `${doings.slice(0, -1).join(', ')} or ${doings[doings.length - 1]}`;
}

/** "Due Dec 15, 2026" or "Due Dec 15, 2026 at 15:00", in the library's
 * own time as the server gives it. */
export function dueText(dueOn: string, dueTime: string | null): string {
  return `${formatDayShort(dueOn)}${dueTime ? ` at ${dueTime}` : ''}`;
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

/** What a patron is told when signing in or linking with the library's
 * sign-in service didn't work (the ``service_error`` the API sends them
 * back with); null for none. */
export function serviceErrorText(code: string | null, label: string): string | null {
  switch (code) {
    case null:
    case '':
      return null;
    case 'not_linked':
      return `Your ${label} account isn't linked to a library card yet. Sign in with your card and PIN or a link `
        + `sent to your email, then link it from your account.`;
    case 'sign_in_first':
      return `Sign in with your card and PIN or a link sent to your email first, then link your ${label} account.`;
    case 'linked_elsewhere':
      return `That ${label} account is linked to another library card.`;
    case 'already_linked':
      return `Your library card is linked to another ${label} account. Unlink it first.`;
    case 'cancelled':
      return `Signing in with ${label} was cancelled.`;
    case 'expired':
      return `Signing in with ${label} took too long or was started in another window. Try again.`;
    case 'unavailable':
    case 'busy':
      return `${label} can't be reached just now. Try again in a moment, or sign in another way.`;
    default:
      return `Signing in with ${label} didn't work. Try again, or sign in another way.`;
  }
}
