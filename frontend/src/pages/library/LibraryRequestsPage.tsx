/**
 * LibraryRequestsPage — the reading-room desk.
 *
 * Route: /organizations/:orgId/library/requests
 *         (?patron=<id> places a request for that patron)
 *
 * Place a request by scanning a card and a barcode (or for a patron chosen on
 * their page), then take each request through its steps: at the desk, hand
 * out, take back, back to the shelf, or cancel. The copy's status follows the
 * request. Seeing requests takes library.circulation.view, which shows which
 * patron asked for which copy; acting on them library.circulation.edit.
 */
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { BarChart3, BookOpen, DoorOpen, ListChecks } from 'lucide-react';
import {
  createLibraryRequest,
  getLibraryPatron,
  getLibraryRequests,
  type LibraryRequest,
  type LibraryRequestStatus,
} from '../../lib/api/library';
import { formatDayShort, formatNumber, formatTime } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import RequestActions from '../../components/library/RequestActions';
import { copyLabel, isOpen } from '../../components/library/libraryRequests';

const LIMIT = 25;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

type Show = 'open' | 'pending' | 'on_hold' | 'in_use' | 'closed';
const SHOW: { value: Show; label: string }[] = [
  { value: 'open', label: 'Open' },
  { value: 'pending', label: 'To fetch' },
  { value: 'on_hold', label: 'At the desk' },
  { value: 'in_use', label: 'In use' },
  { value: 'closed', label: 'Finished and cancelled' },
];

const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

function PlaceRequest({ orgId, patronId, onPlaced }: {
  orgId: string;
  patronId: string | null;
  onPlaced: (request: LibraryRequest) => void;
}) {
  const uid = useId();
  const [card, setCard] = useState('');
  const [barcode, setBarcode] = useState('');
  const [neededOn, setNeededOn] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const cardRef = useRef<HTMLInputElement>(null);
  const barcodeRef = useRef<HTMLInputElement>(null);
  // The patron chosen on their own page; reading them takes library.patrons.view.
  const { data: patron } = useQuery({
    queryKey: ['library-patron', orgId, patronId],
    queryFn: () => getLibraryPatron(orgId, patronId!),
    enabled: !!patronId,
    retry: false,
  });
  const forPatron = patronId && patron ? patron : null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!forPatron && !card.trim()) {
      setError('Enter the patron’s card number.');
      cardRef.current?.focus();
      return;
    }
    if (!barcode.trim()) {
      setError('Enter the copy’s barcode.');
      barcodeRef.current?.focus();
      return;
    }
    setSaving(true);
    try {
      const placed = await createLibraryRequest(orgId, {
        ...(forPatron ? { patron_id: forPatron.patron_id } : { card_number: card.trim() }),
        barcode: barcode.trim(),
        needed_on: neededOn || null,
        notes: notes.trim() || null,
      });
      setBarcode('');
      setNotes('');
      setNeededOn('');
      if (!forPatron) setCard('');
      onPlaced(placed);
      (forPatron ? barcodeRef : cardRef).current?.focus();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={submit} noValidate aria-labelledby={`${uid}-title`} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6">
      <h2 id={`${uid}-title`} className="text-lg font-medium text-ink mb-3">
        Place a request{forPatron ? ` for ${forPatron.display_name}` : ''}
      </h2>
      {forPatron?.blocked && (
        <p className="mb-3 text-sm text-semantic-error">
          {forPatron.display_name} is blocked, so a request for them will be refused until the block ends or is lifted.
        </p>
      )}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {!forPatron && (
          <div>
            <label htmlFor={`${uid}-card`} className="block text-sm font-medium text-ink mb-1">Card number</label>
            <input id={`${uid}-card`} ref={cardRef} value={card} onChange={(e) => setCard(e.target.value)} className={fieldClass} autoComplete="off" />
          </div>
        )}
        <div>
          <label htmlFor={`${uid}-barcode`} className="block text-sm font-medium text-ink mb-1">Barcode</label>
          <input id={`${uid}-barcode`} ref={barcodeRef} value={barcode} onChange={(e) => setBarcode(e.target.value)} className={fieldClass} autoComplete="off" />
        </div>
        <div>
          <label htmlFor={`${uid}-needed`} className="block text-sm font-medium text-ink mb-1">Needed on (optional)</label>
          <input
            id={`${uid}-needed`}
            type="date"
            value={neededOn}
            onChange={(e) => setNeededOn(e.target.value)}
            aria-describedby={`${uid}-needed-hint`}
            className={fieldClass}
          />
          <p id={`${uid}-needed-hint`} className="text-xs text-archive mt-1">Empty: as soon as it can be fetched.</p>
        </div>
        <div>
          <label htmlFor={`${uid}-notes`} className="block text-sm font-medium text-ink mb-1">Notes (optional)</label>
          <input
            id={`${uid}-notes`}
            value={notes}
            maxLength={4000}
            onChange={(e) => setNotes(e.target.value)}
            aria-describedby={`${uid}-notes-hint`}
            className={fieldClass}
          />
          <p id={`${uid}-notes-hint`} className="text-xs text-archive mt-1">Such as the box or folder wanted.</p>
        </div>
      </div>
      {error && <p role="alert" className="text-sm text-semantic-error mt-3">{error}</p>}
      <div className="flex flex-wrap items-center gap-3 mt-4">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Placing…' : 'Place request'}
        </button>
        {forPatron && (
          <Link to="." className={`text-sm text-bark hover:text-copper-dark rounded ${focusRing}`}>
            Request for someone else
          </Link>
        )}
      </div>
    </form>
  );
}

function StatusCell({ request }: { request: LibraryRequest }) {
  return (
    <>
      <span className="text-ink">{request.status_label}</span>
      {request.in_use_since && <span className="block text-sm text-archive">Since {formatTime(request.in_use_since)}</span>}
      {request.status === 'pending' && request.needed_on && (
        <span className="block text-sm text-archive">Needed {formatDayShort(request.needed_on)}</span>
      )}
      {request.use_count > 0 && !request.in_use_since && (
        <span className="block text-sm text-archive">Handed out {plural(request.use_count, 'time', 'times')}</span>
      )}
      {request.cancel_reason && <span className="block text-sm text-archive">{request.cancel_reason}</span>}
      {request.placed_online && <span className="block text-sm text-archive">Requested online</span>}
    </>
  );
}

export default function LibraryRequestsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const [params] = useSearchParams();
  const patronId = params.get('patron');
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const canAct = hasPermission('library.circulation.edit');
  const canSeePatrons = hasPermission('library.patrons.view');
  const [show, setShow] = useState<Show>('open');
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [offset, setOffset] = useState(0);
  const [said, setSaid] = useState('');
  const [failure, setFailure] = useState('');

  useEffect(() => {
    const t = setTimeout(() => { setDebounced(search.trim()); setOffset(0); }, 300);
    return () => clearTimeout(t);
  }, [search]);

  const { data, isLoading, error } = useQuery({
    queryKey: ['library-requests', orgId, show, debounced, offset],
    queryFn: () => getLibraryRequests(orgId!, { status: show, q: debounced || undefined, limit: LIMIT, offset }),
    enabled: !!orgId,
    placeholderData: keepPreviousData,
  });
  const { data: open } = useQuery({
    queryKey: ['library-requests', orgId, 'counts'],
    queryFn: async () => {
      const counts = await Promise.all((['pending', 'on_hold', 'in_use'] as LibraryRequestStatus[]).map(
        (status) => getLibraryRequests(orgId!, { status, limit: 1 }).then((r) => r.total),
      ));
      return { pending: counts[0], on_hold: counts[1], in_use: counts[2] };
    },
    enabled: !!orgId,
  });

  if (!orgId) return null;
  const base = `/organizations/${orgId}/library`;
  const requests = data?.items ?? [];
  const total = data?.total ?? 0;
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + LIMIT, total);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['library-requests', orgId] });
  const done = (_request: LibraryRequest, message: string) => {
    setFailure('');
    setSaid(message);
    void refresh();
  };
  const placed = (request: LibraryRequest) => {
    setFailure('');
    setSaid(`Requested: ${copyLabel(request.item)}, for ${request.patron?.display_name ?? 'the patron'}. It is on the paging list.`);
    void refresh();
  };

  return (
    <div className="max-w-6xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-3">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true">
              <BookOpen size={28} className="text-bark" />
            </div>
            <div>
              <h1 className="text-2xl font-semibold text-ink">Reading room</h1>
              <p className="text-sm text-archive mt-0.5">
                {open
                  ? `${formatNumber(open.pending)} to fetch · ${formatNumber(open.on_hold)} at the desk · ${formatNumber(open.in_use)} in use`
                  : 'Loading…'}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap gap-3">
            <Link to={`${base}/visits`} className={`btn btn-tertiary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
              <DoorOpen size={18} aria-hidden="true" />
              Sign-in register
            </Link>
            <Link to={`${base}/requests/statistics`} className={`btn btn-tertiary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
              <BarChart3 size={18} aria-hidden="true" />
              Statistics
            </Link>
            <Link to={`${base}/requests/paging`} className={`btn btn-secondary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
              <ListChecks size={18} aria-hidden="true" />
              Paging list
            </Link>
          </div>
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Requests to use copies in the reading room. A copy is fetched, kept at the desk, handed out and taken back as
          often as the researcher needs, then returned to the shelf; its status follows the request.
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 mb-4 text-semantic-error">
          {failure}
        </p>
      )}

      {canAct && <PlaceRequest key={patronId ?? 'desk'} orgId={orgId} patronId={patronId} onPlaced={placed} />}

      <div role="search" aria-label="Requests" className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6 grid gap-4 sm:grid-cols-[1fr_2fr]">
        <div>
          <label htmlFor={`${uid}-show`} className="block text-sm font-medium text-ink mb-1">Show</label>
          <select id={`${uid}-show`} value={show} onChange={(e) => { setShow(e.target.value as Show); setOffset(0); }} className={fieldClass}>
            {SHOW.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${uid}-search`} className="block text-sm font-medium text-ink mb-1">Search requests</label>
          <input
            id={`${uid}-search`}
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-describedby={`${uid}-search-hint`}
            className={fieldClass}
          />
          <p id={`${uid}-search-hint`} className="text-xs text-archive mt-1">A patron’s name or card number, a barcode, or a title.</p>
        </div>
      </div>

      {isLoading && !data ? (
        <div className="flex items-center justify-center min-h-[20vh]"><MadronaLoader label="Loading requests…" /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load requests: {(error as Error).message}
        </p>
      ) : requests.length === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
          <h2 className="text-lg font-medium text-forest">{debounced ? 'No requests match' : 'No requests here'}</h2>
        </div>
      ) : (
        <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
          <table className="w-full">
            <caption className="sr-only">
              {SHOW.find((s) => s.value === show)?.label} requests{total > LIMIT ? `, showing ${first} to ${last} of ${total}` : ''}
            </caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Copy</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Patron</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Status</th>
                {canAct && <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Next</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {requests.map((r) => (
                <tr key={r.request_id} className="align-top">
                  <th scope="row" className="px-4 py-3 text-left font-normal">
                    {r.item ? (
                      <Link to={`${base}/${r.item.bib_record_id}`} className={`text-bark hover:text-copper-dark font-medium rounded ${focusRing}`}>
                        {copyLabel(r.item)}
                      </Link>
                    ) : <span className="text-archive">{copyLabel(null)}</span>}
                    {r.item && (
                      <div className="text-sm text-archive">
                        {[r.item.call_number, r.item.location_path, r.item.barcode && `Barcode ${r.item.barcode}`].filter(Boolean).join(' · ')}
                      </div>
                    )}
                    {r.item?.restricted && <div className="text-sm text-semantic-warning">Restricted: seen only with permission</div>}
                    {r.notes && <div className="text-sm text-ink mt-1">{r.notes}</div>}
                  </th>
                  <td className="px-4 py-3 text-ink">
                    {!r.patron ? <span className="text-archive">A deleted patron</span> : canSeePatrons ? (
                      <Link to={`${base}/patrons/${r.patron.patron_id}`} className={`text-bark hover:text-copper-dark rounded ${focusRing}`}>
                        {r.patron.display_name}
                      </Link>
                    ) : r.patron.display_name}
                    {r.patron?.card_number && <div className="text-sm text-archive">Card {r.patron.card_number}</div>}
                    {r.patron?.status === 'expired' && isOpen(r.status) && (
                      <div className="text-sm text-semantic-error">Registration ended {formatDayShort(r.patron.expires_on)}</div>
                    )}
                    {r.patron?.blocked && isOpen(r.status) && (
                      <div className="text-sm text-semantic-error">Blocked: can&apos;t be handed anything</div>
                    )}
                  </td>
                  <td className="px-4 py-3"><StatusCell request={r} /></td>
                  {canAct && (
                    <td className="px-4 py-3">
                      <RequestActions orgId={orgId} request={r} onDone={done} onError={setFailure} />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {data && total > LIMIT && (
        <nav aria-label="Request pages" className="mt-6 flex items-center justify-between">
          <p className="text-sm text-archive">Showing {first} to {last} of {formatNumber(total)}</p>
          <div className="flex gap-2">
            <button type="button" onClick={() => setOffset(Math.max(0, offset - LIMIT))} disabled={offset === 0} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
              Previous page
            </button>
            <button type="button" onClick={() => setOffset(offset + LIMIT)} disabled={offset + LIMIT >= total} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
              Next page
            </button>
          </div>
        </nav>
      )}
    </div>
  );
}
