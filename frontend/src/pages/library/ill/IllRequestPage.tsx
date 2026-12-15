/**
 * IllRequestPage — one interlibrary loan request: where it is, what to do
 * next, who it's for, whom has been asked, and what was said and done.
 *
 * Route: /organizations/:orgId/library/ill/requests/:requestId
 *
 * The library lending it sees nothing of who it's for (the server doesn't
 * say). Nor does whoever runs interlibrary loan, unless they're on the staff
 * of the library borrowing it (``sees_reader``); they're told so. Backend:
 * routers/ill_requests.py.
 */
import { useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeftRight } from 'lucide-react';
import { getIllLibrary, illKeys } from '../../../lib/api/ill';
import { changeIllRequest, getIllRequest, illRequestKeys, printIll, type IllRequest } from '../../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { firstField, useFocusWhenLost } from '../../../lib/focusWhenLost';
import { formatDateTime, formatDayShort } from '@/lib/formatters';
import { saveFile } from '../../../lib/saveFile';
import { usePermissions } from '../../../hooks/usePermissions';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import IllForWhomFields from '../../../components/ill/IllForWhomFields';
import IllMessages from '../../../components/ill/IllMessages';
import IllOutside from '../../../components/ill/IllOutside';
import IllRequestActions from '../../../components/ill/IllRequestActions';
import { PageHeader, Section, WideTable } from '../../../components/ill/illUi';
import { button, linkClass } from '../../../components/ill/illStyles';
import { forWhomFormOf, forWhomOf } from '../../../components/ill/illForWhom';
import { IllStages } from '../../../components/ill/IllStages';
import {
  ATTEMPT_LABELS, eventText, ILL_STAGES, illStageOf, STATUS_LABELS, THEIR_REFUSALS, whereItIs,
} from '../../../components/ill/illRequestText';

const SOON = 15_000;

function Facts({ facts }: { facts: [string, ReactNode][] }) {
  return (
    <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[10rem_1fr]">
      {facts.filter(([, v]) => v).map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-archive">{label}</dt>
          <dd className="text-ink whitespace-pre-line break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Strap({ orgId, request: r }: { orgId: string; request: IllRequest }) {
  const [state, setState] = useState<'' | 'making' | 'made'>('');
  const [error, setError] = useState('');
  const print = async () => {
    if (state === 'making') return;
    setState('making');
    setError('');
    try {
      saveFile(await printIll(orgId, { kind: 'straps', requests: [r.request_id] }), `strap-ILL${r.number}.pdf`);
      setState('made');
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
      setState('');
    }
  };
  return (
    <div className="mt-3">
      <button type="button" className={button.secondary} aria-disabled={state === 'making' || undefined} onClick={() => void print()}>
        {state === 'making' ? 'Making the strap…' : 'Print a strap'}
      </button>
      <p role="status" className="sr-only">{state === 'made' ? 'Strap downloaded' : ''}</p>
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
    </div>
  );
}

/** Where to send it, or send it back. */
function SendTo({ orgId, libraryId, back }: { orgId: string; libraryId: string; back: boolean }) {
  const { data: l } = useQuery({ queryKey: illKeys.library(orgId, libraryId), queryFn: () => getIllLibrary(orgId, libraryId) });
  if (!l) return null;
  const place = [[l.city, l.state].filter(Boolean).join(', '), l.postal_code].filter(Boolean).join(' ');
  return (
    <div className="mt-3">
      <Facts facts={[
        [back ? 'Send it back to' : 'Send it to', [l.name, l.street, place].filter(Boolean).join('\n')],
        ['Courier stop', l.courier_stop],
        ['Note', l.delivery_note],
        ['Phone', l.phone],
      ]} />
    </div>
  );
}

function ForWhom({ orgId, request: r, canEdit, onSaved }: {
  orgId: string;
  request: IllRequest;
  canEdit: boolean;
  onSaved: (r: IllRequest) => void;
}) {
  const [changing, setChanging] = useState(false);
  const [form, setForm] = useState(() => forWhomFormOf(r));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const changeRef = useRef<HTMLButtonElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  useFocusWhenLost(changing, () => (changing ? firstField(formRef.current) : changeRef.current));
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    setSaving(true);
    setError('');
    try {
      onSaved(await changeIllRequest(orgId, r.request_id, forWhomOf(form)));
      setChanging(false);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };
  const facts: [string, ReactNode][] = [
    ['Name', r.patron_name], ['Card number', r.patron_barcode],
    ['Email', r.patron_email && <a href={`mailto:${r.patron_email}`} className={linkClass}>{r.patron_email}</a>],
    ['Phone', r.patron_phone],
    ['Requested', r.placed_by === 'patron' && (r.reader_checked
      ? 'By the reader, whose card and PIN your library’s system knew'
      : 'By the reader, whose card hasn’t been checked')],
    ['Needed by', r.needed_by && formatDayShort(r.needed_by)],
    ['Collected', r.collected_at && formatDateTime(r.collected_at)],
    ['Note to the lender', r.note], ['Your staff’s note', r.staff_note],
  ];
  // Whoever runs interlibrary loan, and isn't on the library's staff, sees the
  // rest: the server doesn't say who, and refuses a change to it.
  if (!r.sees_reader) {
    return (
      <Section title="Who it’s for" intro={`Only the staff of ${r.borrower.name} see who it’s for.`}>
        {facts.some(([, v]) => v) && <Facts facts={facts} />}
      </Section>
    );
  }
  return (
    <Section title="Who it’s for" action={canEdit && !changing && (
      <button ref={changeRef} type="button" className={button.secondary}
        onClick={() => { setForm(forWhomFormOf(r)); setChanging(true); }}>Change</button>
    )}>
      {changing ? (
        <form ref={formRef} onSubmit={(e) => void save(e)} noValidate aria-label="Who it’s for" className="space-y-4">
          <IllForWhomFields form={form} onChange={setForm} />
          {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
          <div className="flex flex-wrap gap-2">
            <button type="submit" aria-disabled={saving || undefined} className={button.primary}>{saving ? 'Saving…' : 'Save'}</button>
            <button type="button" className={button.tertiary} onClick={() => setChanging(false)}>Cancel</button>
          </div>
        </form>
      ) : facts.some(([, v]) => v) ? <Facts facts={facts} /> : <p className="text-sm text-ink">Not given.</p>}
    </Section>
  );
}

function Asked({ request: r }: { request: IllRequest }) {
  const asking = ['review', 'asking', 'unfilled'].includes(r.status);
  return (
    <Section title="Libraries asked">
      {r.attempts.length === 0 ? <p className="text-sm text-ink">None.</p> : (
        <WideTable label="Libraries asked">
          <table className="w-full text-sm" aria-label="Libraries asked">
            <thead>
              <tr className="text-left text-archive border-b border-lichen">
                <th scope="col" className="py-2 pr-4 font-medium">Library</th>
                <th scope="col" className="py-2 pr-4 font-medium">Answer</th>
                <th scope="col" className="py-2 pr-4 font-medium">Asked</th>
                <th scope="col" className="py-2 font-medium">Note</th>
              </tr>
            </thead>
            <tbody>
              {r.attempts.map((a) => (
                <tr key={a.library.library_id} className="border-b border-lichen align-top">
                  <th scope="row" className="py-2 pr-4 text-left font-normal text-ink">
                    {a.library.name}
                    <span className="block text-xs text-archive">{[a.location, a.call_number].filter(Boolean).join(', ')}</span>
                  </th>
                  <td className="py-2 pr-4 text-ink">
                    {a.status === 'queued' && !asking ? 'Not asked' : ATTEMPT_LABELS[a.status]}{a.status === 'no' && a.reason && `: ${THEIR_REFUSALS[a.reason]}`}
                  </td>
                  <td className="py-2 pr-4 text-ink">{a.asked_at ? formatDateTime(a.asked_at) : '—'}</td>
                  <td className="py-2 text-ink break-words">{a.note || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </WideTable>
      )}
    </Section>
  );
}

export default function IllRequestPage() {
  const { orgId = '', requestId = '' } = useParams<{ orgId: string; requestId: string }>();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const [said, setSaid] = useState('');
  const key = illRequestKeys.one(orgId, requestId);
  const { data: r, error, isLoading } = useQuery({
    queryKey: key,
    queryFn: () => getIllRequest(orgId, requestId),
    // Another system is told things, and says them, in its own time.
    refetchInterval: ({ state }) => (['iso18626', 'illiad'].includes(state.data?.outside?.how ?? '') ? SOON : false),
  });
  const list = `/organizations/${orgId}/library/ill/requests`;

  if (isLoading) return <MadronaLoader />;
  if (!r) {
    return (
      <div className="max-w-6xl mx-auto text-sm">
        <p role="alert" className="text-semantic-error">{getFriendlyErrorMessage(error)}</p>
        <Link to={list} className={linkClass}>All requests</Link>
      </div>
    );
  }
  const canAct = hasPermission('ill.request');
  // Nobody here works at a library outside the group, though whoever runs
  // interlibrary loan may act for it.
  const borrowing = r.sides.includes('borrower') && r.outside?.side !== 'borrower';
  const lending = r.sides.includes('lender') && r.outside?.side !== 'lender';
  const choosing = r.sides.includes('borrower');
  const open = !['done', 'cancelled', 'lost'].includes(r.status);
  const keep = (saved: IllRequest, words = '') => {
    queryClient.setQueryData(key, saved);
    void queryClient.invalidateQueries({ queryKey: [...illRequestKeys.all(orgId), 'list'] });
    void queryClient.invalidateQueries({ queryKey: [...illRequestKeys.all(orgId), 'counts'] });
    setSaid(words);
  };
  const sending = lending && ['asking', 'sending'].includes(r.status);
  const returning = borrowing && r.lender && r.status === 'received';
  const label = STATUS_LABELS[borrowing || (choosing && ['review', 'unfilled'].includes(r.status)) ? 'borrowing' : 'lending'][r.status];
  return (
    <div className="relative max-w-6xl mx-auto">
      <PageHeader icon={ArrowLeftRight} title={r.title} back={{ to: `${list}?side=${borrowing ? 'borrowing' : 'lending'}`, label: 'All requests' }}
        intro={[`Request ${r.number}`, r.author, r.format_label, r.year].filter(Boolean).join(' · ')} />
      <p role="status" className="sr-only">{said}</p>
      <Section title={label}>
        <IllStages stages={ILL_STAGES} at={illStageOf(r.status)} />
        <p className="text-sm text-ink mb-3">
          {whereItIs(r)}
          {r.renewal === 'asked' && ['shipped', 'received'].includes(r.status) && ` ${r.borrower.name} has asked for more time.`}
          {r.renewal === 'no' && r.status === 'received' && ` ${r.lender?.name} couldn’t give more time.`}
        </p>
        {canAct && (
          <IllRequestActions key={r.request_id} orgId={orgId} request={r}
            onDone={(saved) => keep(saved, whereItIs(saved))}
            onStale={() => void queryClient.invalidateQueries({ queryKey: key })} />
        )}
        {sending && <SendTo orgId={orgId} libraryId={r.borrower.library_id} back={false} />}
        {returning && <SendTo orgId={orgId} libraryId={r.lender!.library_id} back />}
        {(sending || returning) && <Strap orgId={orgId} request={r} />}
      </Section>
      {r.outside && <IllOutside orgId={orgId} request={r} outside={r.outside} canAct={canAct} onDone={keep} />}
      <Section title="What it is">
        <Facts facts={[
          ['For', r.borrower.name], ['From', r.lender?.name],
          ['On the shelf at', [r.location, r.call_number].filter(Boolean).join(', ')],
          ['Needed by', !borrowing && r.needed_by && formatDayShort(r.needed_by)],
          ['Their note', !borrowing && r.note],
          ['Due back', r.due_on && formatDayShort(r.due_on)], ['Its barcode', r.item_barcode],
          ['Publisher', r.publisher], ['Edition', r.edition], ['ISBN', r.isbns.slice(0, 6).join(', ')],
          ['OCLC number', r.oclc], ['LCCN', r.lccn],
        ]} />
      </Section>
      {borrowing && <ForWhom orgId={orgId} request={r} canEdit={canAct && open} onSaved={(saved) => keep(saved, 'Saved')} />}
      <IllMessages orgId={orgId} request={r} canWrite={canAct} onSent={(saved) => keep(saved)} />
      {choosing && <Asked request={r} />}
      <Section title="What’s been done">
        <ol className="space-y-2 text-sm">
          {[...r.events].reverse().map((e, i) => (
            <li key={`${e.at} ${i}`}>
              <span className="text-ink">{eventText(e)}</span>
              {typeof e.detail.note === 'string' && <span className="block text-ink whitespace-pre-line pl-3 border-l-2 border-lichen">{e.detail.note}</span>}
              <span className="block text-xs text-archive">{[formatDateTime(e.at), e.who].filter(Boolean).join(' · ')}</span>
            </li>
          ))}
        </ol>
      </Section>
    </div>
  );
}
