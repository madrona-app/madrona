/**
 * PatronStanding — how a patron stands with the library, at a glance: what
 * they have, owe and can collect, and why they can't borrow if they can't.
 */
import { Ban } from 'lucide-react';
import { cn } from '../../../lib/utils';
import type { LibraryDeskPatron } from '../../../lib/api/library';
import { formatDayShort } from '../../../lib/formatters';
import { copyWithBarcode } from '../holdText';
import { patronFacts } from './deskText';

export default function PatronStanding({ patron, blockSaid = false, className }: {
  patron: LibraryDeskPatron;
  /** The page says already that they are blocked. */
  blockSaid?: boolean;
  className?: string;
}) {
  return (
    <div className={className}>
      <ul aria-label="How they stand" className="flex flex-wrap gap-2">
        {patronFacts(patron).map((f) => (
          <li
            key={f.key}
            className={cn(
              'rounded-full border px-3 py-1 text-sm',
              f.tone === 'bad' ? 'border-semantic-error/40 bg-semantic-error/10 text-semantic-error font-medium'
                : f.tone === 'good' ? 'border-semantic-success/40 bg-semantic-success/10 text-ink font-medium'
                  : 'border-lichen bg-lichen/40 text-ink',
            )}
          >
            {f.text}
          </li>
        ))}
      </ul>
      {patron.cannot_borrow && !blockSaid && (
        <p className="mt-3 flex gap-2 rounded-lg border border-semantic-error/40 bg-semantic-error/10 p-3 font-medium text-semantic-error">
          <Ban size={20} className="mt-0.5 shrink-0" aria-hidden="true" />
          {patron.cannot_borrow}
        </p>
      )}
      {patron.holds_ready.length > 0 && (
        <div className="mt-3 rounded-lg border border-semantic-success/40 bg-semantic-success/10 p-3">
          <h3 className="text-sm font-medium text-ink">On the hold shelf for them</h3>
          <ul className="text-sm text-ink">
            {patron.holds_ready.map((h) => (
              <li key={h.hold_id}>
                {h.item ? copyWithBarcode(h.item) : h.record?.title ?? 'A deleted record'}
                {h.pickup_by && (h.past_pickup ? `, not collected by ${formatDayShort(h.pickup_by)}` : `, to collect by ${formatDayShort(h.pickup_by)}`)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
