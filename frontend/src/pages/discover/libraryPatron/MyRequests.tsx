/**
 * MyRequests — the reading-room requests on a patron's account page: what
 * they have asked for and where each stands (requested, ready at the desk,
 * in use, returned, cancelled), with Cancel on one the library hasn't
 * fetched yet. A cancelled request moves to Earlier, and focus goes to the
 * Open heading rather than to the page.
 */
import { useRef } from 'react';
import { Link } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { cancelMyLibraryRequest, type MyLibraryRequest, type MyLibraryRequests } from '../../../lib/api/discoverLibraryPatron';
import { formatDateShort, formatDayShort } from '@/lib/formatters';
import { myRequestsKey } from './useLibraryPatronSession';
import { PATRON_LINK_CLASS } from './patronText';
import { useFocusWhenLost } from '../../../lib/focusWhenLost';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

function RequestRow({ orgSlug, request, onCancel }: {
  orgSlug: string;
  request: MyLibraryRequest;
  onCancel?: (request: MyLibraryRequest) => void;
}) {
  const title = request.title ?? 'An item no longer in the catalog';
  return (
    <li className="py-3 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        {request.bib_record_id ? (
          <Link to={`/c/${orgSlug}/library/${request.bib_record_id}`} className={PATRON_LINK_CLASS}>{title}</Link>
        ) : <span className="text-ink">{title}</span>}
        {request.copy && <span className="text-archive">{`, ${request.copy}`}</span>}
        <p className="text-sm text-archive">
          {[
            request.status_label,
            request.requested_at && `requested ${formatDateShort(request.requested_at)}`,
            request.needed_on && request.status === 'pending' && `for ${formatDayShort(request.needed_on)}`,
          ].filter(Boolean).join(' · ')}
        </p>
        {request.notes && <p className="text-sm text-archive">{request.notes}</p>}
      </div>
      {onCancel && request.can_cancel && (
        <button
          type="button"
          onClick={() => onCancel(request)}
          aria-label={`Cancel request: ${title}`}
          className={`btn btn-tertiary min-h-[44px] ${focusRing}`}
        >
          Cancel
        </button>
      )}
    </li>
  );
}

export function MyRequests({ orgSlug, data, note, canRequest, report }: {
  orgSlug: string;
  data: MyLibraryRequests;
  /** What the library tells patrons when they request. */
  note: string | null;
  /** The library takes requests from its catalog now. */
  canRequest: boolean;
  report: { said: (text: string) => void; failed: (text: string) => void };
}) {
  const queryClient = useQueryClient();
  const openRef = useRef<HTMLHeadingElement>(null);
  // A request cancelled here takes its row away; other changes move no one.
  const cancelled = useRef(false);
  useFocusWhenLost(data, () => (cancelled.current ? openRef.current : null));
  const cancel = async (request: MyLibraryRequest) => {
    cancelled.current = true;
    try {
      await cancelMyLibraryRequest(orgSlug, request.request_id);
      report.said(`Cancelled: ${request.title ?? 'the request'}.`);
      void queryClient.invalidateQueries({ queryKey: myRequestsKey(orgSlug) });
    } catch (err) {
      report.failed(err instanceof Error ? err.message : 'The request could not be cancelled.');
    }
  };

  return (
    <section aria-labelledby="patron-requests" className="mb-8">
      <h2 id="patron-requests" className="text-lg font-semibold text-forest mb-2">Reading-room requests</h2>
      {note && <p className="mb-4 text-ink whitespace-pre-line">{note}</p>}
      <section aria-labelledby="patron-open-requests" className="mb-6">
        <h3 id="patron-open-requests" ref={openRef} tabIndex={-1} className="text-base font-semibold text-ink mb-1">Open</h3>
        {data.open.length === 0 ? (
          <p className="text-archive">
            {canRequest ? (
              <>Nothing requested. Find an item in the <Link to={`/c/${orgSlug}/library`} className={PATRON_LINK_CLASS}>library catalog</Link> and request a copy.</>
            ) : 'Nothing requested.'}
          </p>
        ) : (
          <ul className="divide-y divide-lichen">
            {data.open.map((r) => <RequestRow key={r.request_id} orgSlug={orgSlug} request={r} onCancel={(x) => void cancel(x)} />)}
          </ul>
        )}
        {data.open.some((r) => !r.can_cancel) && (
          <p className="text-sm text-archive mt-2">Once an item is at the desk, tell the reading-room staff if you no longer need it.</p>
        )}
      </section>
      {data.closed.length > 0 && (
        <section aria-labelledby="patron-closed-requests">
          <h3 id="patron-closed-requests" className="text-base font-semibold text-ink mb-1">Earlier</h3>
          <ul className="divide-y divide-lichen">
            {data.closed.map((r) => <RequestRow key={r.request_id} orgSlug={orgSlug} request={r} />)}
          </ul>
        </section>
      )}
    </section>
  );
}
