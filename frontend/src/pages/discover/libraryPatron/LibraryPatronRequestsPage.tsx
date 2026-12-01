/**
 * LibraryPatronRequestsPage — a signed-in patron's reading-room requests.
 *
 * Route: /c/:orgSlug/library/patron/requests
 *
 * What they have asked for and where each request stands (requested, ready at
 * the desk, in use, returned, cancelled), with a way to cancel one the library
 * hasn't fetched yet, and to sign out. It also says if they can't request
 * now: a registration that has ended, or a block, with what the library tells
 * them.
 */
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  cancelMyLibraryRequest,
  getMyLibraryRequests,
  libraryPatronSignOut,
  type MyLibraryRequest,
} from '../../../lib/api/discoverLibraryPatron';
import { ApiError } from '../../../lib/apiClient';
import { formatDateShort, formatDayShort } from '@/lib/formatters';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { PatronPageLayout } from './PatronPageLayout';
import { myRequestsKey, patronSessionKey } from './useLibraryPatronSession';
import { cannotRequest, PATRON_LINK_CLASS, patronPath } from './patronText';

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

function Requests({ orgSlug, note }: { orgSlug: string; note: string | null }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [said, setSaid] = useState('');
  const [failure, setFailure] = useState('');
  const { data, isLoading, error } = useQuery({
    queryKey: myRequestsKey(orgSlug),
    queryFn: () => getMyLibraryRequests(orgSlug),
    retry: false,
  });

  if (isLoading) return <div className="flex justify-center py-16"><MadronaLoader label="Loading your requests…" /></div>;
  if (error instanceof ApiError && error.status === 401) {
    return (
      <>
        <h1 className="font-serif text-3xl font-light text-ink mb-4">My requests</h1>
        <p className="text-ink mb-4">Sign in to see your requests.</p>
        <Link to={patronPath(orgSlug, 'sign-in')} className={PATRON_LINK_CLASS}>Sign in</Link>
      </>
    );
  }
  if (error || !data) {
    return <p role="alert" className="text-semantic-error">Your requests could not be loaded. Try again in a moment.</p>;
  }

  const cancel = async (request: MyLibraryRequest) => {
    setFailure('');
    try {
      await cancelMyLibraryRequest(orgSlug, request.request_id);
      setSaid(`Cancelled: ${request.title ?? 'the request'}.`);
      void queryClient.invalidateQueries({ queryKey: myRequestsKey(orgSlug) });
    } catch (err) {
      setFailure(err instanceof Error ? err.message : 'The request could not be cancelled.');
    }
  };
  const signOut = async () => {
    try {
      await libraryPatronSignOut(orgSlug);
    } finally {
      queryClient.removeQueries({ queryKey: myRequestsKey(orgSlug) });
      void queryClient.invalidateQueries({ queryKey: patronSessionKey(orgSlug) });
      navigate(`/c/${orgSlug}/library`);
    }
  };
  const blocked = cannotRequest(data.patron);

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
        <div>
          <h1 className="font-serif text-3xl font-light text-ink">My requests</h1>
          <p className="text-archive mt-1">
            {data.patron.display_name}{data.patron.card_number ? ` · Card ${data.patron.card_number}` : ''}
          </p>
        </div>
        <button type="button" onClick={() => void signOut()} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
          Sign out
        </button>
      </div>
      {blocked && <p className="mb-4 p-3 rounded border border-semantic-error/30 bg-semantic-error/10 text-semantic-error">{blocked}</p>}
      {note && <p className="mb-4 text-ink whitespace-pre-line">{note}</p>}
      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && <p role="alert" className="mb-4 text-sm text-semantic-error">{failure}</p>}

      <section aria-labelledby="patron-open-requests" className="mb-8">
        <h2 id="patron-open-requests" className="text-lg font-semibold text-forest mb-2">Open</h2>
        {data.open.length === 0 ? (
          <p className="text-archive">
            Nothing requested. Find an item in the <Link to={`/c/${orgSlug}/library`} className={PATRON_LINK_CLASS}>library catalog</Link> and request a copy.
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
          <h2 id="patron-closed-requests" className="text-lg font-semibold text-forest mb-2">Earlier</h2>
          <ul className="divide-y divide-lichen">
            {data.closed.map((r) => <RequestRow key={r.request_id} orgSlug={orgSlug} request={r} />)}
          </ul>
        </section>
      )}
    </>
  );
}

export default function LibraryPatronRequestsPage() {
  const { orgSlug = '' } = useParams<{ orgSlug: string }>();
  return (
    <PatronPageLayout orgSlug={orgSlug} title="My requests">
      {(session) => <Requests orgSlug={orgSlug} note={session.note} />}
    </PatronPageLayout>
  );
}
