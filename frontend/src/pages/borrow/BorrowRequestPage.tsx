/**
 * BorrowRequestPage — where something a reader asked for is, and what they can
 * do about it.
 *
 * Route: /borrow/:orgSlug/requests/:requestId#key
 *
 * The key is in the link they were emailed; whoever is signed in with the card
 * it was asked for with needs none.
 */
import { useId, useRef, useState } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Helmet } from 'react-helmet-async';
import { Check, Circle } from 'lucide-react';
import { ApiError } from '../../lib/apiClient';
import { doToReaderRequest, getReaderRequest, readerKeys, readerMessage, type ReaderRequest } from '../../lib/api/illReaders';
import { useFocusWhenLost } from '../../lib/focusWhenLost';
import { formatDayShort } from '@/lib/formatters';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { Section } from '../../components/bridge/illUi';
import { button, linkClass } from '../../components/bridge/illStyles';
import { isOver, readerSentence, readerStatus, STAGES, stageOf } from './readerText';

function Stages({ request }: { request: ReaderRequest }) {
  const at = stageOf(request);
  if (at === null) return null;
  return (
    <ol aria-label="How far it has got" className="flex flex-col gap-x-6 gap-y-2 mb-4 text-sm sm:flex-row sm:flex-wrap">
      {STAGES.map((stage, i) => {
        const reached = i <= at;
        const Icon = reached ? Check : Circle;
        return (
          <li key={stage} aria-current={i === at ? 'step' : undefined}
            className={`flex items-center gap-1.5 ${i === at ? 'font-semibold text-ink' : 'text-archive'}`}>
            <Icon size={16} aria-hidden="true" className={reached ? 'text-semantic-success' : ''} />
            {stage}{reached && i < at && <span className="sr-only"> (done)</span>}
          </li>
        );
      })}
    </ol>
  );
}

function Doings({ slug, request: r, requestKey, onDone }: {
  slug: string;
  request: ReaderRequest;
  requestKey: string;
  onDone: (r: ReaderRequest) => void;
}) {
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const yesRef = useRef<HTMLButtonElement>(null);
  const firstRef = useRef<HTMLButtonElement>(null);
  const sureId = useId();
  useFocusWhenLost(sure, () => (sure ? yesRef.current : firstRef.current));
  const act = async (action: 'cancel' | 'renew') => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      onDone(await doToReaderRequest(slug, r.request_id, requestKey, action));
      setSure(false);
    } catch (err) {
      setError(readerMessage(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mt-4">
      {sure ? (
        <div role="group" aria-labelledby={sureId} className="space-y-2">
          <p id={sureId}>Cancel your request for it?</p>
          <div className="flex flex-wrap gap-2">
            <button ref={yesRef} type="button" aria-disabled={busy || undefined} className={button.primary} onClick={() => void act('cancel')}>
              {busy ? 'Cancelling…' : 'Yes, cancel it'}
            </button>
            <button type="button" className={button.tertiary} onClick={() => setSure(false)}>No, keep it</button>
          </div>
        </div>
      ) : (
        <>
          {r.may.includes('cancel') && (
            <button ref={firstRef} type="button" className={button.secondary} onClick={() => setSure(true)}>I don’t want it any more</button>
          )}
          {r.may.includes('renew') && (
            <button type="button" aria-disabled={busy || undefined} className={button.secondary} onClick={() => void act('renew')}>
              {busy ? 'Asking…' : 'Ask to keep it for longer'}
            </button>
          )}
        </>
      )}
      {error && <p role="alert" className="mt-2 text-sm text-semantic-error">{error}</p>}
    </div>
  );
}

const RENEWAL = {
  asked: 'You’ve asked to keep it for longer. You’ll be told what the library that lent it says.',
  yes: 'You were given longer.',
  no: 'The library that lent it can’t give you longer.',
};

export default function BorrowRequestPage() {
  const { orgSlug = '', requestId = '' } = useParams<{ orgSlug: string; requestId: string }>();
  const queryClient = useQueryClient();
  const key = useLocation().hash.slice(1);
  const queryKey = readerKeys.request(orgSlug, requestId, key);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [said, setSaid] = useState('');
  useFocusWhenLost(said, () => headingRef.current);
  const { data: r, error } = useQuery({
    queryKey,
    queryFn: () => getReaderRequest(orgSlug, requestId, key),
    retry: (failures, e) => failures < 2 && !(e instanceof ApiError),
  });
  const mine = `/borrow/${orgSlug}/mine`;
  return (
    <div className="max-w-3xl mx-auto">
      <Helmet><meta name="robots" content="noindex" /></Helmet>
      <p className="mb-2 text-sm"><Link to={mine} className={linkClass}>My requests</Link></p>
      <p role="status" className="sr-only">{said}</p>
      {!r && !error && <div className="flex justify-center py-20"><MadronaLoader /></div>}
      {error && (
        <>
          <h1 className="text-2xl font-semibold mb-2">That request isn’t here</h1>
          <p className="mb-2">{readerMessage(error)}</p>
          <p><Link to={mine} className={linkClass}>Sign in, or have a new link emailed to you</Link></p>
        </>
      )}
      {r && (
        <>
          <h1 ref={headingRef} tabIndex={-1} className="text-2xl font-semibold text-ink break-words focus:outline-none">{r.title}</h1>
          <p className="text-archive mb-4">{[r.author, r.format_label, r.year].filter(Boolean).join(' · ')}</p>
          <Section title={readerStatus(r)}>
            <Stages request={r} />
            <p>{readerSentence(r)} {r.renewal && r.status === 'received' && RENEWAL[r.renewal]}</p>
            {r.needed_by && !isOver(r) && <p className="mt-2 text-sm text-archive">You need it by {formatDayShort(r.needed_by)}.</p>}
            <Doings slug={orgSlug} request={r} requestKey={key} onDone={(now) => {
              queryClient.setQueryData(queryKey, now);
              void queryClient.invalidateQueries({ queryKey: readerKeys.mine(orgSlug) });
              setSaid(now.status === 'cancelled' ? 'Cancelled' : 'You’ve asked to keep it for longer');
            }} />
          </Section>
          <Section title="Any questions?">
            <p>
              Ask {r.library.name}, about interlibrary loan {r.number}.
              {r.library.phone && <> Phone <a href={`tel:${r.library.phone.replace(/[^+\d]/g, '')}`} className={linkClass}>{r.library.phone}</a>.</>}
              {r.library.email && <> Email <a href={`mailto:${r.library.email}`} className={linkClass}>{r.library.email}</a>.</>}
            </p>
          </Section>
        </>
      )}
    </div>
  );
}
