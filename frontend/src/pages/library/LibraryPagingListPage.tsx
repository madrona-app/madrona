/**
 * LibraryPagingListPage — what to fetch from the shelves, in the order a
 * page walks them.
 *
 * Route: /organizations/:orgId/library/requests/paging
 *
 * Requests waiting to be fetched, by location and then call number, for today
 * (or up to a later day), at one location and the locations inside it or
 * everywhere. It prints as call slips; each copy brought back is marked at the
 * desk from here. Takes library.circulation.view; marking, .edit.
 */
import { useId, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, ListChecks, Printer } from 'lucide-react';
import { getLibraryPagingList, getShelvingLocations, type LibraryRequest } from '../../lib/api/library';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import RequestActions from '../../components/library/RequestActions';
import { copyLabel } from '../../components/library/libraryRequests';
import { today } from '../../lib/libraryDates';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

/** The requests in shelf order, run together by location. */
function byLocation(requests: LibraryRequest[]): { location: string; requests: LibraryRequest[] }[] {
  const groups: { location: string; requests: LibraryRequest[] }[] = [];
  for (const r of requests) {
    const location = r.item?.location_path ?? 'No location';
    const last = groups[groups.length - 1];
    if (last && last.location === location) last.requests.push(r);
    else groups.push({ location, requests: [r] });
  }
  return groups;
}

export default function LibraryPagingListPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const canAct = hasPermission('library.circulation.edit');
  const [locationId, setLocationId] = useState('');
  const [through, setThrough] = useState(today());
  const [said, setSaid] = useState('');
  const [failure, setFailure] = useState('');

  const { data, isLoading, error } = useQuery({
    queryKey: ['library-requests', orgId, 'paging', locationId, through],
    queryFn: () => getLibraryPagingList(orgId!, { location_id: locationId || undefined, through: through || undefined }),
    enabled: !!orgId,
  });
  const { data: locations } = useQuery({
    queryKey: ['library-locations', orgId],
    queryFn: () => getShelvingLocations(orgId!),
    enabled: !!orgId,
  });

  if (!orgId) return null;
  const base = `/organizations/${orgId}/library`;
  const requests = data?.items ?? [];
  const total = data?.total ?? 0;
  const done = (_r: LibraryRequest, message: string) => {
    setFailure('');
    setSaid(message);
    void queryClient.invalidateQueries({ queryKey: ['library-requests', orgId] });
  };

  return (
    <div className="max-w-5xl mx-auto">
      <Link to={`${base}/requests`} className={`inline-flex items-center gap-1 text-sm text-bark hover:text-copper-dark mb-3 rounded print:hidden ${focusRing}`}>
        <ArrowLeft size={16} aria-hidden="true" />
        Reading room
      </Link>
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4 print:border-0 print:px-0">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0 print:hidden" aria-hidden="true">
              <ListChecks size={28} className="text-bark" />
            </div>
            <div>
              <h1 className="text-2xl font-semibold text-ink">Paging list</h1>
              <p className="text-sm text-archive mt-0.5">
                {data ? `${formatNumber(total)} to fetch, needed by ${formatDayShort(data.through)}` : 'Loading…'}
              </p>
            </div>
          </div>
          <button type="button" onClick={() => window.print()} className={`btn btn-secondary flex items-center gap-2 min-h-[44px] print:hidden ${focusRing}`}>
            <Printer size={18} aria-hidden="true" />
            Print
          </button>
        </div>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 mb-4 text-semantic-error print:hidden">
          {failure}
        </p>
      )}

      <div role="search" aria-label="Paging list" className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6 grid gap-4 sm:grid-cols-2 print:hidden">
        <div>
          <label htmlFor={`${uid}-location`} className="block text-sm font-medium text-ink mb-1">Location</label>
          <select id={`${uid}-location`} value={locationId} onChange={(e) => setLocationId(e.target.value)} className={fieldClass}>
            <option value="">Everywhere</option>
            {(locations?.items ?? []).map((l) => <option key={l.location_id} value={l.location_id}>{l.path}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${uid}-through`} className="block text-sm font-medium text-ink mb-1">Needed by</label>
          <input
            id={`${uid}-through`}
            type="date"
            value={through}
            onChange={(e) => setThrough(e.target.value)}
            aria-describedby={`${uid}-through-hint`}
            className={fieldClass}
          />
          <p id={`${uid}-through-hint`} className="text-xs text-archive mt-1">
            Requests for this day or before, and those for no particular day.
          </p>
        </div>
      </div>

      {isLoading ? (
        <div className="flex items-center justify-center min-h-[20vh]"><MadronaLoader label="Loading the paging list…" /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load the paging list: {(error as Error).message}
        </p>
      ) : requests.length === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
          <h2 className="text-lg font-medium text-forest">Nothing to fetch</h2>
        </div>
      ) : (
        <>
          {total > requests.length && (
            <p className="text-sm text-archive mb-3">Showing the first {formatNumber(requests.length)} of {formatNumber(total)}.</p>
          )}
          {byLocation(requests).map((group) => (
            <section key={group.location} aria-label={group.location} className="mb-6 break-inside-avoid">
              <h2 className="text-lg font-medium text-ink mb-2">{group.location}</h2>
              <ol className="bg-parchment border border-lichen rounded-lg divide-y divide-lichen">
                {group.requests.map((r) => (
                  <li key={r.request_id} className="px-4 py-3 flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3 break-inside-avoid">
                    <div className="min-w-0">
                      <p className="font-medium text-ink">
                        {r.item?.call_number && <span className="font-mono mr-2">{r.item.call_number}</span>}
                        {copyLabel(r.item)}
                      </p>
                      <p className="text-sm text-archive">
                        {[
                          r.item?.statement_of_responsibility,
                          r.item?.barcode && `Barcode ${r.item.barcode}`,
                          r.item?.copy_number && `Copy ${r.item.copy_number}`,
                        ].filter(Boolean).join(' · ')}
                      </p>
                      <p className="text-sm text-ink">
                        For {r.patron?.display_name ?? 'a deleted patron'}
                        {r.patron?.card_number ? ` (card ${r.patron.card_number})` : ''}
                        {r.needed_on ? `, needed ${formatDayShort(r.needed_on)}` : ''}
                      </p>
                      {r.notes && <p className="text-sm text-ink">{r.notes}</p>}
                      {r.item?.restricted && <p className="text-sm text-semantic-error">Restricted: seen only with permission</p>}
                    </div>
                    {canAct && (
                      <div className="print:hidden shrink-0">
                        <RequestActions orgId={orgId} request={r} onDone={done} onError={setFailure} />
                      </div>
                    )}
                  </li>
                ))}
              </ol>
            </section>
          ))}
        </>
      )}
    </div>
  );
}
