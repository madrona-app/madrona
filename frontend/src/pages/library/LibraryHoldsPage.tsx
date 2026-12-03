/**
 * LibraryHoldsPage — the holds desk.
 *
 * Route: /organizations/:orgId/library/holds
 *         (?patron=<id> places holds for, and lists the holds of, that patron)
 *
 * Place a hold for a patron on a title (or one copy), put aside a copy
 * pulled from the shelf for its next hold, and see the holds: copies on the
 * hold shelf with the day to collect them by, the queue of waiting holds,
 * the copies on the shelf that holds are waiting for (in shelf order, to
 * print and pull), and closed holds. Clearing the hold shelf expires holds
 * not collected in time and says where each copy goes now. Copies checked
 * in at the loans desk go to their next hold by themselves. Seeing holds
 * takes library.circulation.view; placing and changing them
 * library.circulation.edit.
 */
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { Bookmark, Printer } from 'lucide-react';
import {
  clearLibraryHoldShelf,
  getLibraryHolds,
  getLibraryHoldsToPull,
  getLibraryPatron,
  putAsideLibraryCopy,
  type HoldStatusFilter,
  type LibraryHold,
  type LibraryHoldShelving,
} from '../../lib/api/library';
import { formatDateShort, formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import ConfirmDialog from '../../components/ConfirmDialog';
import HoldActions from '../../components/library/HoldActions';
import PlaceHold from '../../components/library/PlaceHold';
import { copyLabel } from '../../components/library/libraryRequests';
import {
  HOLD_STATUS_LABELS, copyWithBarcode, holdShelfNotice, holdState, holdTarget, isOpenHold, libraryHoldsQueryKey,
  shelvingNotice,
} from '../../components/library/holdText';

const LIMIT = 25;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const th = 'px-4 py-3 text-left text-sm font-medium text-ink';

type Show = Exclude<HoldStatusFilter, 'open'> | 'pull';

const SHOW: { value: Show; label: string }[] = [
  { value: 'ready', label: 'On the hold shelf' },
  { value: 'waiting', label: 'Waiting' },
  { value: 'pull', label: 'Copies to pull' },
  { value: 'closed', label: 'Closed' },
  { value: 'all', label: 'All' },
];

function PutAside({ orgId, onAside }: { orgId: string; onAside: (hold: LibraryHold) => void }) {
  const uid = useId();
  const [barcode, setBarcode] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const ref = useRef<HTMLInputElement>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!barcode.trim()) {
      setError('Enter the copy’s barcode.');
      ref.current?.focus();
      return;
    }
    setSaving(true);
    try {
      onAside(await putAsideLibraryCopy(orgId, { barcode: barcode.trim() }));
      setBarcode('');
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
      ref.current?.focus();
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate aria-labelledby={`${uid}-title`} className="bg-parchment border border-lichen rounded-lg px-6 py-4">
      <h2 id={`${uid}-title`} className="text-lg font-medium text-ink mb-1">Put a copy aside</h2>
      <p className="text-sm text-archive mb-3">A copy pulled from the shelf goes to its first hold. Copies checked in go by themselves.</p>
      {error && <p role="alert" className="mb-3 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{error}</p>}
      <label htmlFor={`${uid}-barcode`} className="block text-sm font-medium text-ink mb-1">Barcode</label>
      <input id={`${uid}-barcode`} ref={ref} value={barcode} onChange={(e) => setBarcode(e.target.value)} autoComplete="off" className={fieldClass} />
      <button type="submit" disabled={saving} className={`btn btn-secondary min-h-[44px] mt-4 ${focusRing}`}>{saving ? 'Putting aside…' : 'Put aside'}</button>
    </form>
  );
}

function PatronCell({ hold, base, canSeePatrons }: { hold: LibraryHold; base: string; canSeePatrons: boolean }) {
  if (!hold.patron) return <span className="text-archive">{hold.anonymized ? 'Patron not kept' : 'A deleted patron'}</span>;
  return (
    <>
      {canSeePatrons ? (
        <Link to={`${base}/patrons/${hold.patron.patron_id}`} className={`text-bark hover:text-copper-dark rounded ${focusRing}`}>{hold.patron.display_name}</Link>
      ) : hold.patron.display_name}
      {hold.patron.card_number && <span className="block text-sm text-archive">Card {hold.patron.card_number}</span>}
      {hold.patron.blocked && isOpenHold(hold) && <span className="block text-sm text-semantic-error">Blocked: can&apos;t borrow</span>}
    </>
  );
}

export default function LibraryHoldsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const [params] = useSearchParams();
  const patronId = params.get('patron');
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const canAct = hasPermission('library.circulation.edit');
  const canSeePatrons = hasPermission('library.patrons.view');
  const [show, setShow] = useState<Show>(patronId ? 'all' : 'ready');
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [offset, setOffset] = useState(0);
  const [said, setSaid] = useState('');
  const [notices, setNotices] = useState<string[]>([]);
  const [failure, setFailure] = useState('');
  const [confirmClear, setConfirmClear] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => { setDebounced(search.trim()); setOffset(0); }, 300);
    return () => clearTimeout(t);
  }, [search]);

  const { data: patron } = useQuery({
    queryKey: ['library-patron', orgId, patronId],
    queryFn: () => getLibraryPatron(orgId!, patronId!),
    enabled: !!orgId && !!patronId,
    retry: false,
  });
  const listing = show !== 'pull';
  const { data, isLoading, error } = useQuery({
    queryKey: [...libraryHoldsQueryKey(orgId), show, debounced, patronId, offset],
    queryFn: () => getLibraryHolds(orgId!, {
      status: show as HoldStatusFilter, q: debounced || undefined, patron_id: patronId || undefined, limit: LIMIT, offset,
    }),
    enabled: !!orgId && listing,
    placeholderData: keepPreviousData,
  });
  const { data: pulls, isLoading: pullsLoading, error: pullsError } = useQuery({
    queryKey: [...libraryHoldsQueryKey(orgId), 'to-pull'],
    queryFn: () => getLibraryHoldsToPull(orgId!),
    enabled: !!orgId && !listing,
  });
  const { data: counts } = useQuery({
    queryKey: [...libraryHoldsQueryKey(orgId), 'counts'],
    queryFn: async () => {
      const [ready, waiting] = await Promise.all([
        getLibraryHolds(orgId!, { status: 'ready', limit: 1 }),
        getLibraryHolds(orgId!, { status: 'waiting', limit: 1 }),
      ]);
      return { ready: ready.total, waiting: waiting.total };
    },
    enabled: !!orgId,
  });

  if (!orgId) return null;
  const base = `/organizations/${orgId}/library`;
  const holds = data?.items ?? [];
  const total = data?.total ?? 0;
  const forPatron = patronId && patron ? { patron_id: patron.patron_id, display_name: patron.display_name } : null;
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: libraryHoldsQueryKey(orgId) });
    void queryClient.invalidateQueries({ queryKey: ['library-loans', orgId] });
  };
  const done = (message: string, shown: string[] = []) => {
    setFailure('');
    setSaid(message);
    setNotices(shown);
    refresh();
  };
  const moved = (copyNow?: LibraryHoldShelving | null) => (copyNow ? [shelvingNotice(copyNow)] : []);

  const clear = async () => {
    setConfirmClear(false);
    try {
      const out = await clearLibraryHoldShelf(orgId);
      const summary = out.expired || out.lapsed
        ? `Hold shelf cleared: ${formatNumber(out.expired)} not collected in time, ${formatNumber(out.lapsed)} no longer needed.`
        : 'Nothing to clear: every hold on the shelf can still be collected.';
      done(summary, [summary, ...out.copies.map(shelvingNotice)]);
    } catch (err) {
      setFailure((err as Error).message);
    }
  };

  return (
    <div className="max-w-6xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4 print:hidden">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-3">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><Bookmark size={28} className="text-bark" /></div>
            <div>
              <h1 className="text-2xl font-semibold text-ink">Holds{forPatron ? `: ${forPatron.display_name}` : ''}</h1>
              <p className="text-sm text-archive mt-0.5">
                {counts ? `${formatNumber(counts.ready)} on the hold shelf · ${formatNumber(counts.waiting)} waiting` : 'Loading…'}
              </p>
            </div>
          </div>
          {forPatron && <Link to="." className={`btn btn-tertiary min-h-[44px] flex items-center ${focusRing}`}>All holds</Link>}
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Patrons waiting to borrow a title, in the order they asked. A copy checked in, or pulled from the shelf, is put
          aside for the first hold it can fill and kept on the hold shelf for the patron to collect. Holds allowed, and
          how many, come from the loan policies and patron categories; how long copies wait, from the library&apos;s settings.
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 mb-4 text-semantic-error">{failure}</p>}
      {notices.length > 0 && (
        <div className="bg-semantic-success/10 border border-semantic-success/30 rounded-lg p-4 mb-4 print:hidden">
          <ul className="space-y-1 text-ink">{notices.map((n) => <li key={n}>{n}</li>)}</ul>
          <button type="button" onClick={() => setNotices([])} className={`btn btn-tertiary min-h-[44px] mt-2 ${focusRing}`}>Done</button>
        </div>
      )}

      {canAct && (
        <div className="grid gap-4 lg:grid-cols-[2fr_1fr] mb-6 print:hidden">
          <PlaceHold
            key={patronId ?? 'desk'}
            orgId={orgId}
            patron={forPatron}
            title={forPatron ? `Place a hold for ${forPatron.display_name}` : 'Place a hold'}
            onPlaced={(h) => {
              const message = `Hold placed: ${holdTarget(h)}, for ${h.patron?.display_name ?? 'the patron'}; ${holdState(h).toLowerCase()}.`;
              done(message, [message]);
            }}
          />
          <PutAside orgId={orgId} onAside={(h) => { const m = `${copyWithBarcode(h.item)}: ${holdShelfNotice(h)}`; done(m, [m]); }} />
        </div>
      )}

      <div className="flex flex-wrap items-end gap-4 mb-4 print:hidden">
        <div>
          <label htmlFor={`${uid}-show`} className="block text-sm font-medium text-ink mb-1">Show</label>
          <select id={`${uid}-show`} value={show} onChange={(e) => { setShow(e.target.value as Show); setOffset(0); }} className={fieldClass}>
            {SHOW.filter((s) => !(patronId && s.value === 'pull')).map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
        </div>
        {listing ? (
          <div className="grow max-w-md">
            <label htmlFor={`${uid}-search`} className="block text-sm font-medium text-ink mb-1">Search holds</label>
            <input id={`${uid}-search`} type="search" value={search} onChange={(e) => setSearch(e.target.value)} aria-describedby={`${uid}-search-hint`} className={fieldClass} />
            <p id={`${uid}-search-hint`} className="text-xs text-archive mt-1">A patron’s name or card number, or a title.</p>
          </div>
        ) : (
          <button type="button" onClick={() => window.print()} className={`btn btn-secondary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
            <Printer size={18} aria-hidden="true" />
            Print the list
          </button>
        )}
        {show === 'ready' && canAct && (
          <button type="button" onClick={() => setConfirmClear(true)} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Clear the hold shelf</button>
        )}
      </div>

      {!listing ? (
        pullsLoading ? (
          <div className="flex justify-center py-16"><MadronaLoader label="Loading copies to pull…" /></div>
        ) : pullsError ? (
          <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">Could not load the copies to pull: {(pullsError as Error).message}</p>
        ) : !pulls?.items.length ? (
          <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
            <h2 className="text-lg font-medium text-forest">Nothing to pull</h2>
            <p className="text-sm text-archive mt-1">No hold is waiting for a copy that is on the shelf.</p>
          </div>
        ) : (
          <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
            <table className="w-full">
              <caption className="text-left px-4 pt-3 text-sm text-archive">
                Copies to pull for holds, in shelf order. Scan each one under “Put a copy aside”.
              </caption>
              <thead className="bg-stone/50">
                <tr>
                  <th scope="col" className={th}>Location</th>
                  <th scope="col" className={th}>Call number</th>
                  <th scope="col" className={th}>Copy</th>
                  <th scope="col" className={th}>For</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-lichen">
                {pulls.items.map(({ item, hold }) => (
                  <tr key={item.item_id} className="align-top">
                    <td className="px-4 py-3 text-ink">{item.location_path ?? '—'}</td>
                    <td className="px-4 py-3 text-ink">{item.call_number ?? '—'}</td>
                    <th scope="row" className="px-4 py-3 text-left font-normal">
                      <span className="font-medium text-ink">{copyLabel(item)}</span>
                      {item.barcode && <span className="block text-sm text-archive">Barcode {item.barcode}</span>}
                    </th>
                    <td className="px-4 py-3 text-ink">
                      <PatronCell hold={hold} base={base} canSeePatrons={canSeePatrons} />
                      <span className="block text-sm text-archive">Placed {formatDateShort(hold.placed_at)}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : isLoading && !data ? (
        <div className="flex justify-center py-16"><MadronaLoader label="Loading holds…" /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">Could not load holds: {(error as Error).message}</p>
      ) : holds.length === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
          <h2 className="text-lg font-medium text-forest">
            {show === 'ready' ? 'Nothing on the hold shelf' : show === 'waiting' ? 'No one is waiting' : 'No holds'}
          </h2>
        </div>
      ) : (
        <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
          <table className="w-full">
            <caption className="sr-only">Holds{total > LIMIT ? `, showing ${offset + 1} to ${Math.min(offset + LIMIT, total)} of ${total}` : ''}</caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className={th}>On</th>
                <th scope="col" className={th}>Patron</th>
                <th scope="col" className={th}>Status</th>
                <th scope="col" className={th}>Placed</th>
                {canAct && <th scope="col" className={th}><span className="sr-only">Actions</span></th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {holds.map((hold) => {
                const recordId = hold.record?.bib_record_id ?? hold.item?.bib_record_id;
                return (
                  <tr key={hold.hold_id} className="align-top">
                    <th scope="row" className="px-4 py-3 text-left font-normal">
                      {recordId ? (
                        <Link to={`${base}/${recordId}`} className={`text-bark hover:text-copper-dark font-medium rounded ${focusRing}`}>{holdTarget(hold)}</Link>
                      ) : <span className="text-archive">{holdTarget(hold)}</span>}
                      {hold.status === 'ready' && hold.item?.barcode && <span className="block text-sm text-archive">Barcode {hold.item.barcode}</span>}
                      {hold.notes && <span className="block text-sm text-archive">{hold.notes}</span>}
                    </th>
                    <td className="px-4 py-3 text-ink"><PatronCell hold={hold} base={base} canSeePatrons={canSeePatrons} /></td>
                    <td className="px-4 py-3 text-ink">
                      <span className="block font-medium">{HOLD_STATUS_LABELS[hold.status]}</span>
                      <span className={`block text-sm ${hold.past_pickup || hold.lapsed ? 'text-semantic-error font-medium' : 'text-archive'}`}>{holdState(hold)}</span>
                    </td>
                    <td className="px-4 py-3 text-ink">
                      {formatDateShort(hold.placed_at)}
                      {hold.placed_online && <span className="block text-sm text-archive">Online</span>}
                    </td>
                    {canAct && (
                      <td className="px-4 py-3">
                        {isOpenHold(hold) && (
                          <HoldActions
                            orgId={orgId}
                            hold={hold}
                            onDone={(message, copyNow) => done(message, moved(copyNow))}
                            onError={setFailure}
                          />
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {listing && data && total > LIMIT && (
        <nav aria-label="Hold pages" className="mt-6 flex items-center justify-between print:hidden">
          <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Previous</button>
          <span className="text-sm text-archive">{`${offset + 1}–${Math.min(offset + LIMIT, total)} of ${total}`}</span>
          <button type="button" disabled={offset + LIMIT >= total} onClick={() => setOffset(offset + LIMIT)} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Next</button>
        </nav>
      )}

      <ConfirmDialog
        isOpen={confirmClear}
        onClose={() => setConfirmClear(false)}
        onConfirm={() => void clear()}
        title="Clear the hold shelf?"
        message="Holds not collected by their day expire, and so do waiting holds past the day they were needed by. Each copy taken off the shelf goes to the next hold, or back to the shelf: you will be told which."
        confirmText="Clear the hold shelf"
      />
    </div>
  );
}
