/**
 * IllRequestsPage — what someone's libraries are borrowing from the others,
 * and lending them.
 *
 * Route: /organizations/:orgId/bridge/ill/requests   (?side, library, show, q, page)
 *
 * Someone who runs interlibrary loan sees every library's. Scanning or typing
 * a request's number opens it. Backend: routers/ill_requests.py.
 */
import { useId, useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { ArrowLeftRight } from 'lucide-react';
import {
  getIllCounts, getIllRequests, illRequestKeys,
  type IllCounts, type IllListQuery, type IllListSide, type IllRequestRow, type IllStatus,
} from '../../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { formatDayShort, formatDateShort, formatNumber } from '@/lib/formatters';
import { useMyIllLibraries } from '../../../hooks/useMyIllLibraries';
import { usePermissions } from '../../../hooks/usePermissions';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { PageHeader, WideTable } from '../../../components/bridge/illUi';
import { button, fieldClass, focusRing, linkClass } from '../../../components/bridge/illStyles';
import { requestNumber, STATUS_LABELS, statusesOf } from '../../../components/bridge/illRequestText';

const PAGE = 50;
const SHOWS = ['todo', 'open', 'closed', 'all'] as const;
type Show = (typeof SHOWS)[number] | IllStatus;

function Row({ orgId, row: r, side }: { orgId: string; row: IllRequestRow; side: IllListSide }) {
  const other = side === 'borrowing' ? r.lender : r.borrower;
  const notes = [
    r.status === 'asking' && r.respond_by && `answer by ${formatDayShort(r.respond_by)}`,
    r.status === 'asking' && !r.lender && 'waiting for a library to open',
    ['shipped', 'received'].includes(r.status) && r.due_on && `${r.overdue ? 'overdue: was due' : 'due back'} ${formatDayShort(r.due_on)}`,
    ['review', 'asking', 'unfilled'].includes(r.status) && r.needed_by && `needed by ${formatDayShort(r.needed_by)}`,
    r.renewal === 'asked' && ['shipped', 'received'].includes(r.status) && 'more time asked for',
  ].filter(Boolean);
  const toDo = r.to_do?.includes(side === 'borrowing' ? 'borrower' : 'lender');
  const whose = side === 'borrowing' ? r.patron_name : [r.location, r.call_number].filter(Boolean).join(', ');
  return (
    <tr className="border-b border-lichen align-top">
      <th scope="row" className={`py-2 pl-2 pr-4 text-left font-normal border-l-4 ${toDo ? 'border-l-bark' : 'border-l-transparent'}`}>
        <Link to={`/organizations/${orgId}/bridge/ill/requests/${r.request_id}`} className={linkClass}>{r.title}</Link>
        <span className="block text-xs text-archive">{[r.author, r.format_label, r.year].filter(Boolean).join(' · ')}</span>
        <span className="block text-xs text-archive sm:hidden">
          {[`Request ${r.number}`, other && `${side === 'borrowing' ? 'from' : 'for'} ${other.name}`, whose].filter(Boolean).join(' · ')}
        </span>
      </th>
      <td className="hidden sm:table-cell py-2 pr-4 text-ink tabular-nums">{r.number}</td>
      <td className="py-2 pr-4">
        {toDo && <span className="block w-fit rounded-full bg-bark/10 px-2 text-xs font-medium text-ink mb-0.5">To do</span>}
        <span className={`font-medium ${r.overdue ? 'text-semantic-error' : 'text-ink'}`}>{STATUS_LABELS[side][r.status]}</span>
        {notes.map((n) => <span key={String(n)} className={`block text-xs ${r.overdue ? 'text-semantic-error' : 'text-archive'}`}>{n}</span>)}
        {r.unread && <span className="block text-xs font-medium text-copper-dark">New message</span>}
      </td>
      <td className="hidden sm:table-cell py-2 pr-4 text-ink">
        {other?.name ?? '—'}
        {r.sides.length === 2 && (
          <span className="block text-xs text-archive">
            {side === 'borrowing' ? `for ${r.borrower.name}` : `from ${r.lender?.name}`}
          </span>
        )}
      </td>
      <td className="hidden sm:table-cell py-2 pr-4 text-ink">{whose || '—'}</td>
      <td className="hidden sm:table-cell py-2 text-ink whitespace-nowrap">{formatDateShort(r.created_at)}</td>
    </tr>
  );
}

const total = (c: IllCounts['borrowing'] | undefined, statuses: IllStatus[]) =>
  c ? statuses.reduce((n, s) => n + (c.by_status[s] ?? 0), 0) : 0;

export default function IllRequestsPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const id = useId();
  const navigate = useNavigate();
  const { hasPermission } = usePermissions();
  const [params, setParams] = useSearchParams();
  const { everything, mayActFor, isLoading: libsLoading } = useMyIllLibraries(orgId);
  const side: IllListSide = params.get('side') === 'lending' ? 'lending' : 'borrowing';
  const library = params.get('library') ?? '';
  const statuses = statusesOf(side);
  const asked = params.get('show') ?? 'open';
  const show: Show = ([...SHOWS, ...statuses] as string[]).includes(asked) ? (asked as Show) : 'open';
  const q = params.get('q') ?? '';
  const page = Math.max(1, Number(params.get('page')) || 1);
  const [draft, setDraft] = useState(q);
  const [from, setFrom] = useState(q);
  if (from !== q) {
    setFrom(q);
    setDraft(q);
  }
  const [missing, setMissing] = useState('');

  const query: IllListQuery = {
    side, library, q, limit: PAGE, offset: (page - 1) * PAGE,
    ...((SHOWS as readonly string[]).includes(show) ? { show: show as IllListQuery['show'] } : { status: show as IllStatus }),
  };
  const { data, error, isLoading } = useQuery({
    queryKey: illRequestKeys.list(orgId, query),
    queryFn: () => getIllRequests(orgId, query),
    placeholderData: keepPreviousData,
  });
  const { data: counts } = useQuery({
    queryKey: illRequestKeys.counts(orgId, library),
    queryFn: () => getIllCounts(orgId, library),
  });

  const go = (change: Record<string, string>) => {
    setMissing('');
    const next = new URLSearchParams(params);
    next.delete('page');
    for (const [k, v] of Object.entries(change)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next);
  };
  const find = async (e: FormEvent) => {
    e.preventDefault();
    const number = requestNumber(draft);
    if (number === null) {
      go({ q: draft.trim() });
      return;
    }
    // A number is a request's, whichever list it's on.
    for (const which of ['borrowing', 'lending'] as const) {
      const found = await getIllRequests(orgId, { side: which, show: 'all', q: String(number), limit: 50 }).catch(() => null);
      const exact = found?.items.find((r) => r.number === number);
      if (exact) {
        navigate(`/organizations/${orgId}/bridge/ill/requests/${exact.request_id}`);
        return;
      }
    }
    // Or the start of a title, or a barcode.
    go({ q: draft.trim() });
    setMissing(`No request is number ${number}.`);
  };

  const here = counts?.[side];
  const open = statuses.filter((s) => !['done', 'cancelled', 'lost'].includes(s));
  const items = data?.items ?? [];
  const pages = Math.ceil((data?.total ?? 0) / PAGE);
  const none = !libsLoading && !everything && mayActFor.length === 0;
  const tab = (which: IllListSide, label: string) => {
    const n = counts?.[which].todo ?? 0;
    const next = new URLSearchParams(library ? { side: which, library } : { side: which });
    return (
      <Link to={`?${next}`} aria-current={side === which ? 'page' : undefined}
        className={`inline-flex items-center min-h-[44px] px-4 border-b-2 text-sm font-medium no-underline ${focusRing} ${side === which ? 'border-bark text-ink' : 'border-transparent text-archive hover:text-ink'}`}>
        {label}
        {n > 0 && ' '}
        {n > 0 && <span className="ml-2 rounded-full bg-bark/10 px-2 text-xs text-ink">{formatNumber(n)} to do</span>}
      </Link>
    );
  };

  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader icon={ArrowLeftRight} title="Requests" intro="What your library is borrowing from the others, and lending them."
        action={hasPermission('ill.request') && (
          <Link to={`/organizations/${orgId}/bridge/ill/search`} className={button.primary}>Find something to borrow</Link>
        )} />
      {none ? (
        <p className="bg-parchment border border-lichen rounded-lg px-6 py-4 text-sm text-ink">
          You aren’t on any library’s staff yet. Whoever runs interlibrary loan can add you, in the library’s entry.
        </p>
      ) : (
        <section aria-labelledby={`${id}-h`} className="bg-parchment border border-lichen rounded-lg px-4 sm:px-6 pb-4 mb-4">
          <h2 id={`${id}-h`} className="sr-only">{side === 'borrowing' ? 'Borrowing' : 'Lending'}</h2>
          <nav aria-label="Borrowing and lending" className="flex border-b border-lichen mb-4 -mx-2">
            {tab('borrowing', 'Borrowing')}
            {tab('lending', 'Lending')}
          </nav>
          <div className="grid gap-3 sm:grid-cols-3 mb-3">
            {mayActFor.length > 1 && (
              <div>
                <label htmlFor={`${id}-lib`} className="block text-sm font-medium text-ink mb-1">Library</label>
                <select id={`${id}-lib`} value={library} className={fieldClass} onChange={(e) => go({ library: e.target.value })}>
                  <option value="">{everything ? 'Every library' : 'All of yours'}</option>
                  {mayActFor.map((l) => <option key={l.library_id} value={l.library_id}>{l.name}</option>)}
                </select>
              </div>
            )}
            <div>
              <label htmlFor={`${id}-show`} className="block text-sm font-medium text-ink mb-1">Show</label>
              <select id={`${id}-show`} value={show} className={fieldClass} onChange={(e) => go({ show: e.target.value === 'open' ? '' : e.target.value })}>
                <option value="open">Open ({formatNumber(total(here, open))})</option>
                <option value="todo">To do ({formatNumber(here?.todo ?? 0)})</option>
                {statuses.map((s) => <option key={s} value={s}>{STATUS_LABELS[side][s]} ({formatNumber(here?.by_status[s] ?? 0)})</option>)}
                <option value="closed">Closed</option>
                <option value="all">All</option>
              </select>
            </div>
            <form role="search" aria-label="Requests" onSubmit={(e) => void find(e)}>
              <label htmlFor={`${id}-q`} className="block text-sm font-medium text-ink mb-1">
                {side === 'borrowing' ? 'Number, title, author or reader' : 'Number, title or author'}
              </label>
              <div className="flex gap-2">
                <input id={`${id}-q`} type="search" value={draft} maxLength={300} className={fieldClass} onChange={(e) => setDraft(e.target.value)} />
                <button type="submit" className={button.secondary}>Find</button>
              </div>
            </form>
          </div>
          {side === 'lending' && (here?.by_status.asking || here?.by_status.sending) ? (
            <p className="text-sm mb-3">
              <Link to={`/organizations/${orgId}/bridge/ill/print${library ? `?library=${library}` : ''}`} className={linkClass}>
                Print the list of what to find, and straps
              </Link>
            </p>
          ) : null}
          {missing && <p role="alert" className="text-sm text-semantic-error mb-2">{missing}</p>}
          {isLoading && <MadronaLoader />}
          {error && <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(error)}</p>}
          {data && (
            <p role="status" className="text-sm text-archive mb-2">
              {data.total === 0
                ? (q ? 'None fit.' : 'None.')
                : `${formatNumber(data.total)} ${data.total === 1 ? 'request' : 'requests'}`}
              {q && <> for “{q}”. <button type="button" className={linkClass} onClick={() => go({ q: '' })}>Show all</button></>}
            </p>
          )}
          {items.length > 0 && (
            <WideTable label={side === 'borrowing' ? 'Requests to borrow' : 'Requests to lend'}>
              <table className="w-full text-sm" aria-label={side === 'borrowing' ? 'Requests to borrow' : 'Requests to lend'}>
                <thead>
                  <tr className="text-left text-archive border-b border-lichen">
                    <th scope="col" className="py-2 pl-3 pr-4 font-medium">Title</th>
                    <th scope="col" className="hidden sm:table-cell py-2 pr-4 font-medium">Number</th>
                    <th scope="col" className="py-2 pr-4 font-medium">Status</th>
                    <th scope="col" className="hidden sm:table-cell py-2 pr-4 font-medium">{side === 'borrowing' ? 'From' : 'For'}</th>
                    <th scope="col" className="hidden sm:table-cell py-2 pr-4 font-medium">{side === 'borrowing' ? 'Reader' : 'On the shelf at'}</th>
                    <th scope="col" className="hidden sm:table-cell py-2 font-medium">Requested</th>
                  </tr>
                </thead>
                <tbody>{items.map((r) => <Row key={r.request_id} orgId={orgId} row={r} side={side} />)}</tbody>
              </table>
            </WideTable>
          )}
          {pages > 1 && (
            <nav aria-label="Pages" className="flex items-center gap-3 mt-3 text-sm text-ink">
              <button type="button" className={button.secondary} aria-disabled={page <= 1 || undefined}
                onClick={() => page > 1 && go({ page: String(page - 1) })}>Newer</button>
              Page {formatNumber(page)} of {formatNumber(pages)}
              <button type="button" className={button.secondary} aria-disabled={page >= pages || undefined}
                onClick={() => page < pages && go({ page: String(page + 1) })}>Older</button>
            </nav>
          )}
          {hasPermission('ill.request') && (
            <p className="text-sm text-ink mt-4">
              Not in any library’s catalog?{' '}
              <Link to={`/organizations/${orgId}/bridge/ill/requests/new`} className={linkClass}>Type the request in</Link>.
            </p>
          )}
        </section>
      )}
    </div>
  );
}
