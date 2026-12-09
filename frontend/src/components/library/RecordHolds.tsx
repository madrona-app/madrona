/**
 * RecordHolds — the holds on a title, on its record's page: copies on the
 * hold shelf, then the queue in order; and placing a hold on it, on any
 * copy or one. Shown to those who may see holds (library.circulation.view).
 */
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getLibraryHolds, type BibHolding, type BibName, type LibraryHoldShelving } from '../../lib/api/library';
import { illSearchPath, lookForRecord } from '../../lib/otherLibraries';
import { useInterlibraryLoan } from '../../hooks/useInterlibraryLoan';
import { usePermissions } from '../../hooks/usePermissions';
import { AddArea } from './AddArea';
import HoldActions from './HoldActions';
import PlaceHold from './PlaceHold';
import { holdPatron, holdState, libraryHoldsQueryKey, shelvingNotice } from './holdText';

const SHOWN = 50;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

type CopyFields = { copy_number: string | null; enumeration: string | null; chronology: string | null; barcode: string | null };

/** "Copy 2, v.2 (H-2)" — what tells a record's copies apart at the desk. */
function copyChoice(item: CopyFields): string {
  const parts = [item.copy_number ? `Copy ${item.copy_number}` : null, item.enumeration, item.chronology].filter(Boolean);
  const label = parts.length ? parts.join(', ') : 'Copy';
  return item.barcode ? `${label} (${item.barcode})` : label;
}

export default function RecordHolds({ orgId, recordId, title, names, holdings }: {
  orgId: string;
  recordId: string;
  title: string;
  names?: BibName[];
  holdings: BibHolding[];
}) {
  const { hasPermission } = usePermissions();
  const { maySearch } = useInterlibraryLoan(orgId);
  const queryClient = useQueryClient();
  const canAct = hasPermission('library.circulation.edit');
  const canSeePatrons = hasPermission('library.patrons.view');
  const [said, setSaid] = useState('');
  const [notice, setNotice] = useState('');
  const [failure, setFailure] = useState('');
  const { data, isLoading, error } = useQuery({
    queryKey: [...libraryHoldsQueryKey(orgId), 'record', recordId],
    queryFn: () => getLibraryHolds(orgId, { status: 'open', bib_record_id: recordId, limit: SHOWN }),
  });
  const base = `/organizations/${orgId}/library`;
  const holds = data?.items ?? [];
  const copies = holdings.flatMap((h) => h.items).filter((i) => !i.withdrawn).map((i) => ({ item_id: i.item_id, label: copyChoice(i) }));
  const done = (message: string, copyNow?: LibraryHoldShelving | null) => {
    setFailure('');
    setSaid(message);
    setNotice(copyNow ? shelvingNotice(copyNow) : '');
    void queryClient.invalidateQueries({ queryKey: libraryHoldsQueryKey(orgId) });
  };

  return (
    <div>
      <p className="text-sm text-archive mb-3">
        Patrons waiting for this title, in order.{' '}
        <Link to={`${base}/holds`} className={`text-copper-dark hover:text-ink underline rounded ${focusRing}`}>The holds desk</Link>
        {maySearch && (
          <>
            {' · '}
            <Link to={illSearchPath(orgId, lookForRecord({ title, names }))} className={`text-copper-dark hover:text-ink underline rounded ${focusRing}`}>
              Other libraries that have it
            </Link>
          </>
        )}
      </p>
      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && <p role="alert" className="mb-3 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{failure}</p>}
      {notice && <p className="mb-3 p-3 rounded-lg bg-semantic-success/10 border border-semantic-success/30 text-sm text-ink">{notice}</p>}
      {isLoading ? (
        <p className="text-sm text-archive">Loading holds…</p>
      ) : error ? (
        <p role="alert" className="text-sm text-semantic-error">Could not load holds: {(error as Error).message}</p>
      ) : holds.length === 0 ? (
        <p className="text-sm text-archive mb-4">No one is waiting for this title.</p>
      ) : (
        <ol className="divide-y divide-lichen mb-4">
          {holds.map((h) => (
            <li key={h.hold_id} className="py-2 flex flex-wrap items-center justify-between gap-3">
              <div>
                {h.patron && canSeePatrons ? (
                  <Link to={`${base}/patrons/${h.patron.patron_id}`} className={`text-copper-dark hover:text-ink rounded ${focusRing}`}>{holdPatron(h)}</Link>
                ) : <span className="text-ink">{holdPatron(h)}</span>}
                <span className={`block text-sm ${h.past_pickup ? 'text-semantic-error font-medium' : 'text-archive'}`}>
                  {h.item_level && h.item ? `${copyChoice(h.item)} only · ` : ''}{holdState(h)}
                </span>
              </div>
              {canAct && <HoldActions orgId={orgId} hold={h} onDone={done} onError={setFailure} />}
            </li>
          ))}
        </ol>
      )}
      {canAct && (
        <AddArea label="Place a hold on this title">
          {({ close }) => (
            <PlaceHold
              orgId={orgId}
              record={{ bib_record_id: recordId, title, copies }}
              title="Place a hold on this title"
              embedded
              onCancel={() => close()}
              onPlaced={(h) => {
                done(`Hold placed for ${h.patron?.display_name ?? 'the patron'}: ${holdState(h).toLowerCase()}.`);
                close();
              }}
            />
          )}
        </AddArea>
      )}
    </div>
  );
}
