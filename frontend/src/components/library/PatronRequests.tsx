/**
 * PatronRequests — a patron's reading-room requests, newest first, on their
 * page, with a way to place one for them. Shown to those who may see requests
 * (library.circulation.view).
 */
import { useId } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getLibraryRequests } from '../../lib/api/library';
import { formatDateShort, formatNumber } from '@/lib/formatters';
import { copyLabel } from './libraryRequests';

const SHOWN = 10;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

export default function PatronRequests({ orgId, patronId, canPlace }: { orgId: string; patronId: string; canPlace: boolean }) {
  const uid = useId();
  const { data, isLoading, error } = useQuery({
    queryKey: ['library-requests', orgId, 'patron', patronId],
    queryFn: () => getLibraryRequests(orgId, { patron_id: patronId, limit: SHOWN }),
  });
  const base = `/organizations/${orgId}/library`;
  const requests = data?.items ?? [];

  return (
    <section aria-labelledby={`${uid}-title`} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mt-6">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
        <h2 id={`${uid}-title`} className="text-lg font-medium text-ink">Reading-room requests</h2>
        {canPlace && (
          <Link to={`${base}/requests?patron=${patronId}`} className={`btn btn-secondary min-h-[44px] flex items-center ${focusRing}`}>
            Place a request
          </Link>
        )}
      </div>
      {isLoading ? (
        <p className="text-sm text-archive">Loading requests…</p>
      ) : error ? (
        <p role="alert" className="text-sm text-semantic-error">Could not load requests: {(error as Error).message}</p>
      ) : requests.length === 0 ? (
        <p className="text-sm text-archive">No requests yet.</p>
      ) : (
        <>
          <ul className="divide-y divide-lichen">
            {requests.map((r) => (
              <li key={r.request_id} className="py-2 flex flex-wrap justify-between gap-2">
                {r.item ? (
                  <Link to={`${base}/${r.item.bib_record_id}`} className={`text-bark hover:text-copper-dark rounded ${focusRing}`}>
                    {copyLabel(r.item)}
                  </Link>
                ) : <span className="text-archive">{copyLabel(null)}</span>}
                <span className="text-sm text-archive">
                  {r.status_label} · requested {formatDateShort(r.created_at)}
                </span>
              </li>
            ))}
          </ul>
          {data && data.total > requests.length && (
            <p className="text-sm text-archive mt-2">
              The {formatNumber(requests.length)} newest of {formatNumber(data.total)}.
            </p>
          )}
        </>
      )}
    </section>
  );
}
