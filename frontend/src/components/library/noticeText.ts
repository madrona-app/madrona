/**
 * How notices to patrons are said on the staff pages: their names, what they
 * were about, and what sending did. Kept out of the .tsx files so those
 * export components only.
 */
import type { LibraryNotice } from '../../lib/api/library';
import { formatDayShort, formatNumber } from '@/lib/formatters';

const ORDINALS = ['first', 'second', 'third'];

/** "Ready to collect", "Due soon", "Overdue (second notice)". */
export function noticeName(n: Pick<LibraryNotice, 'kind' | 'kind_label' | 'stage'>): string {
  if (n.kind === 'overdue' && n.stage > 0) return `${n.kind_label} (${ORDINALS[n.stage - 1] ?? `notice ${n.stage}`} notice)`;
  return n.kind_label;
}

/** "Field guide, copy 1: due Dec 10, 2026". */
export function noticeAbout(n: Pick<LibraryNotice, 'kind' | 'title' | 'item_label' | 'about_on'>): string {
  const what = [n.title ?? 'A title no longer in the catalog', n.item_label].filter(Boolean).join(', ');
  const day = formatDayShort(n.about_on);
  const when = n.kind === 'hold_ready' ? `collect by ${day}`
    : n.kind === 'overdue' || n.kind === 'lost' ? `was due ${day}` : `due ${day}`;
  return `${what}: ${when}`;
}

const count = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

/** What "Send now" did. */
export function sendSummary(out: {
  sent: number; failed: number; no_address: number; more: boolean; skipped: string | null;
}): string {
  if (out.skipped === 'email_off') return 'Nothing was sent: email is turned off on this server.';
  if (out.skipped === 'off') return 'Nothing was sent: no notices are turned on in the library settings.';
  if (out.skipped === 'busy') return 'Notices are being sent already. Try again in a minute.';
  const parts = [];
  if (out.sent) parts.push(`${count(out.sent, 'notice', 'notices')} sent`);
  if (out.failed) parts.push(`${count(out.failed, 'notice', 'notices')} not sent, to try again later`);
  if (out.no_address) parts.push(`${count(out.no_address, 'patron notice', 'patron notices')} with no email address, to tell another way`);
  if (!parts.length) return 'Nothing to send: no notice is due now.';
  return `${parts.join('; ')}.${out.more ? ' More are waiting, and go on the next run.' : ''}`;
}
