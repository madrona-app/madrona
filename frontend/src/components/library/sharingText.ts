/**
 * Words for patron data going to other organizations: consents and the log
 * of what went (PatronSharing, LibrarySharingPage).
 */
import type { LibraryConsent, LibraryDisclosure } from '../../lib/api/library';
import { formatDayShort, formatNumber } from '@/lib/formatters';

const day = (iso: string) => formatDayShort(iso.slice(0, 10));

/** "Agreed 3 Dec 2026, on a signed form, recorded by Jo Reed." */
export function consentText(c: LibraryConsent): string {
  const by = c.given_by ? `, recorded by ${c.given_by}` : '';
  return `Agreed ${day(c.given_at)}, ${c.given_how_label.toLowerCase()}${by}.`;
}

/** "Withdrawn 9 Dec 2026, by email, recorded by Jo Reed." */
export function withdrawnText(c: LibraryConsent): string {
  if (!c.withdrawn_at) return '';
  const by = c.withdrawn_by ? `, recorded by ${c.withdrawn_by}` : '';
  return `Withdrawn ${day(c.withdrawn_at)}, ${(c.withdrawn_how_label ?? '').toLowerCase()}${by}.`;
}

/** Where it went: "State ILL, through ILL proxy" or "Downloaded by Jo Reed for the library's own use". */
export function disclosureTo(d: LibraryDisclosure): string {
  if (d.channel === 'sip2') {
    return `${d.recipient ?? 'Another organization'}${d.account ? `, through ${d.account}` : ''}`;
  }
  const by = d.by ? `Downloaded by ${d.by}` : 'Downloaded';
  return d.recipient ? `${by} for ${d.recipient}` : `${by} for the library's own use`;
}

/** Whom it was about: the patron, or how many patrons. */
export function disclosureAbout(d: LibraryDisclosure): string {
  if (d.patron) return d.card_number ? `${d.patron} (${d.card_number})` : d.patron;
  // An entry for one patron (to a SIP2 account, or a file for an
  // organization) whose patron is gone.
  if (d.patrons === 1 && (d.channel === 'sip2' || d.recipient_id)) return 'A patron since deleted';
  return `${formatNumber(d.patrons)} ${d.patrons === 1 ? 'patron' : 'patrons'}`;
}
