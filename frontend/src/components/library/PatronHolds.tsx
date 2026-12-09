/**
 * PatronHolds — a patron's open holds on their page: copies on the hold
 * shelf for them first, with the day to collect by, then their place in
 * each queue; with ways to place more, and to borrow what the library doesn't
 * have from another. Shown to those who may see holds
 * (library.circulation.view).
 */
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getLibraryHolds } from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';
import { illSearchPath } from '../../lib/otherLibraries';
import { useInterlibraryLoan } from '../../hooks/useInterlibraryLoan';
import { holdState, holdTarget, libraryHoldsQueryKey } from './holdText';

const SHOWN = 20;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

export default function PatronHolds({ orgId, patronId, canPlace }: { orgId: string; patronId: string; canPlace: boolean }) {
  const { data, isLoading, error } = useQuery({
    queryKey: [...libraryHoldsQueryKey(orgId), 'patron', patronId],
    queryFn: () => getLibraryHolds(orgId, { status: 'open', patron_id: patronId, limit: SHOWN }),
  });
  const { mayRequest } = useInterlibraryLoan(orgId);
  const base = `/organizations/${orgId}/library`;
  const holds = data?.items ?? [];
  const ready = holds.filter((h) => h.status === 'ready').length;

  return (
    <div>
      <div className="flex flex-wrap items-center justify-end gap-3 mb-3">
        {mayRequest && (
          <Link to={illSearchPath(orgId, {}, patronId)} className={`btn btn-tertiary min-h-[44px] flex items-center ${focusRing}`}>
            Borrow from another library
          </Link>
        )}
        <Link to={`${base}/holds?patron=${patronId}`} className={`btn btn-secondary min-h-[44px] flex items-center ${focusRing}`}>
          {canPlace ? 'Place a hold for this patron' : 'All their holds'}
        </Link>
      </div>
      {isLoading ? (
        <p className="text-sm text-archive">Loading holds…</p>
      ) : error ? (
        <p role="alert" className="text-sm text-semantic-error">Could not load holds: {(error as Error).message}</p>
      ) : holds.length === 0 ? (
        <p className="text-sm text-archive">No holds.</p>
      ) : (
        <>
          {ready > 0 && <p className="text-sm font-medium text-forest mb-2">{formatNumber(ready)} on the hold shelf to collect</p>}
          <ul className="divide-y divide-lichen">
            {holds.map((h) => {
              const recordId = h.record?.bib_record_id ?? h.item?.bib_record_id;
              return (
                <li key={h.hold_id} className="py-2 flex flex-wrap justify-between gap-2">
                  {recordId ? (
                    <Link to={`${base}/${recordId}`} className={`text-copper-dark hover:text-ink rounded ${focusRing}`}>{holdTarget(h)}</Link>
                  ) : <span className="text-archive">{holdTarget(h)}</span>}
                  <span className={`text-sm ${h.past_pickup ? 'text-semantic-error font-medium' : h.status === 'ready' ? 'text-forest font-medium' : 'text-archive'}`}>
                    {holdState(h)}
                  </span>
                </li>
              );
            })}
          </ul>
          {data && data.total > holds.length && (
            <p className="text-sm text-archive mt-2">
              {formatNumber(holds.length)} of {formatNumber(data.total)}.{' '}
              <Link to={`${base}/holds?patron=${patronId}`} className={`text-copper-dark underline rounded ${focusRing}`}>All their holds</Link>
            </p>
          )}
        </>
      )}
    </div>
  );
}
