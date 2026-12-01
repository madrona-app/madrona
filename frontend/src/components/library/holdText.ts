/**
 * Holds in desk words: what a hold is on, where it stands, and where a copy
 * goes once it is checked in or let go. Kept out of the .tsx files so those
 * export components only.
 */
import type { LibraryHold, LibraryHoldShelving, LibraryHoldStatus, LibraryRequestItem } from '../../lib/api/library';
import { formatDayShort } from '@/lib/formatters';
import { copyLabel } from './libraryRequests';

/** Every holds query starts with this, so one invalidation refreshes them all. */
export const libraryHoldsQueryKey = (orgId: string | undefined) => ['library-holds', orgId];

export const HOLD_STATUS_LABELS: Record<LibraryHoldStatus, string> = {
  waiting: 'Waiting',
  ready: 'On the hold shelf',
  fulfilled: 'Borrowed',
  cancelled: 'Cancelled',
  expired: 'Expired',
};

export const isOpenHold = (hold: LibraryHold) => hold.status === 'waiting' || hold.status === 'ready';

/** "1st", "2nd", "23rd". */
export function ordinal(n: number): string {
  const tens = n % 100;
  const suffix = tens >= 11 && tens <= 13 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10] ?? 'th';
  return `${n}${suffix}`;
}

/** "Lund, Ben (card P-2)", or that the patron was deleted. */
export function holdPatron(hold: LibraryHold): string {
  if (!hold.patron) return 'a deleted patron';
  return hold.patron.card_number ? `${hold.patron.display_name} (card ${hold.patron.card_number})` : hold.patron.display_name;
}

/** The copy's label with its barcode: "Herbal, v.2 (H-2)". */
export function copyWithBarcode(item: LibraryRequestItem | null): string {
  return `${copyLabel(item)}${item?.barcode ? ` (${item.barcode})` : ''}`;
}

/** What it is on: the title, or one copy of it. */
export function holdTarget(hold: LibraryHold): string {
  const title = hold.record?.title ?? hold.item?.title ?? 'A deleted record';
  if (hold.item_level && hold.item) return `${copyLabel(hold.item)}, this copy only`;
  return title;
}

/** Where it stands, in a few words: its place in the queue, or the day to collect it by. */
export function holdState(hold: LibraryHold): string {
  if (hold.status === 'waiting') {
    if (hold.lapsed) return `No longer needed after ${formatDayShort(hold.expires_on)}`;
    if (hold.suspended) return `Suspended until ${formatDayShort(hold.suspended_until)}`;
    const place = hold.queue_position ? `${ordinal(hold.queue_position)} in the queue` : 'In the queue';
    return hold.expires_on ? `${place}, needed by ${formatDayShort(hold.expires_on)}` : place;
  }
  if (hold.status === 'ready') {
    return hold.past_pickup
      ? `Not collected by ${formatDayShort(hold.pickup_by)}`
      : `Collect by ${formatDayShort(hold.pickup_by)}`;
  }
  if (hold.status === 'cancelled' && hold.cancel_reason) return `Cancelled: ${hold.cancel_reason}`;
  return HOLD_STATUS_LABELS[hold.status];
}

/** Said at check-in: the copy goes to the hold shelf, for whom and until when. */
export function holdShelfNotice(hold: LibraryHold): string {
  return `Put it on the hold shelf for ${holdPatron(hold)}, to collect by ${formatDayShort(hold.pickup_by)}.`;
}

/** Where a copy let go of goes now: to the next hold (a new slip), or back to the shelf. */
export function shelvingNotice(shelving: LibraryHoldShelving): string {
  const copy = copyWithBarcode(shelving.item);
  return shelving.hold
    ? `${copy}: now for ${holdPatron(shelving.hold)}, to collect by ${formatDayShort(shelving.hold.pickup_by)}. Give it a new slip.`
    : `${copy}: no one else is waiting; back to the shelf.`;
}
