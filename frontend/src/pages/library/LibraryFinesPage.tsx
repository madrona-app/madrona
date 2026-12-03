/**
 * LibraryFinesPage — what patrons owe the library, and what came in.
 *
 * Route: /organizations/:orgId/library/fines
 *         (?patron=<id> lists that patron's charges)
 *
 * The ledger: every charge, an overdue fine (charged when a late copy is
 * checked in or renewed), a lost copy (charged when a loan is declared
 * lost) or one staff added, with what is still owed on it, and what is
 * owed back to patrons whose lost copies came back. Payments are taken,
 * charges waived or cancelled, and money given back or put towards what is
 * owed, on the patron's page, where their charges are listed. Below,
 * payments, waivers, cancellations and refunds between two days, with money
 * in and out by method for counting the till, and what owed back was put
 * towards what was owed, which moved no money. Seeing all this takes
 * library.circulation.view.
 * Backend: routers/library_fines.py.
 */
import { useEffect, useId, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Coins } from 'lucide-react';
import {
  getLibraryCharges,
  getLibraryPatron,
  getLibraryTransactions,
  libraryChargesQueryKey,
  PAYMENT_METHODS,
  type LibraryChargeKind,
} from '../../lib/api/library';
import { formatDateShort, formatDayShort, formatNumber, formatTime } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { chargeAbout, chargeName, formatMoney } from '../../components/library/fineText';

const LIMIT = 25;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const th = 'px-4 py-3 text-left text-sm font-medium text-ink';
const linkClass = `text-bark hover:text-copper-dark underline underline-offset-2 rounded ${focusRing}`;

type Show = 'owed' | 'settled' | 'refund_due' | 'all';
const SHOWS: { value: Show; label: string }[] = [
  { value: 'owed', label: 'Owed' },
  { value: 'settled', label: 'Settled' },
  { value: 'refund_due', label: 'Owed back to patrons' },
  { value: 'all', label: 'All' },
];
const KINDS: { value: LibraryChargeKind | 'all'; label: string }[] = [
  { value: 'all', label: 'All charges' },
  { value: 'overdue', label: 'Overdue fines' },
  { value: 'lost', label: 'Lost copies' },
  { value: 'lost_processing', label: 'Processing fees' },
  { value: 'manual', label: 'Other charges' },
];

function Pages({ offset, total, onMove }: { offset: number; total: number; onMove: (offset: number) => void }) {
  if (total <= LIMIT) return null;
  return (
    <div className="flex items-center justify-between gap-4 mt-4">
      <button type="button" disabled={offset === 0} onClick={() => onMove(Math.max(0, offset - LIMIT))} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Previous</button>
      <span className="text-sm text-archive">{`${offset + 1}–${Math.min(offset + LIMIT, total)} of ${total}`}</span>
      <button type="button" disabled={offset + LIMIT >= total} onClick={() => onMove(offset + LIMIT)} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Next</button>
    </div>
  );
}

function Takings({ orgId, canSeePatrons }: { orgId: string; canSeePatrons: boolean }) {
  const uid = useId();
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [offset, setOffset] = useState(0);
  const base = `/organizations/${orgId}/library`;
  const badRange = !!start && !!end && end < start;
  const { data, isLoading, error } = useQuery({
    queryKey: [...libraryChargesQueryKey(orgId), 'transactions', start, end, offset],
    queryFn: () => getLibraryTransactions(orgId, {
      start: start || undefined, end: end || start || undefined, limit: LIMIT, offset,
    }),
    enabled: !badRange,
    placeholderData: keepPreviousData,
  });
  const currency = data?.currency ?? 'USD';
  const period = data
    ? data.start === data.end ? formatDayShort(data.start) : `${formatDayShort(data.start)} to ${formatDayShort(data.end)}`
    : '';

  return (
    <section aria-labelledby={`${uid}-heading`} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6">
      <h2 id={`${uid}-heading`} className="text-lg font-medium text-ink mb-1">Payments and waivers</h2>
      <p className="text-sm text-archive mb-4">
        What came in and what was let go, by the library&apos;s days. Empty days: today.
      </p>
      <div className="flex flex-wrap items-end gap-4 mb-4">
        <div>
          <label htmlFor={`${uid}-start`} className="block text-sm font-medium text-ink mb-1">From</label>
          <input id={`${uid}-start`} type="date" value={start} onChange={(e) => { setStart(e.target.value); setOffset(0); }} className={fieldClass} />
        </div>
        <div>
          <label htmlFor={`${uid}-end`} className="block text-sm font-medium text-ink mb-1">To</label>
          <input id={`${uid}-end`} type="date" value={end} onChange={(e) => { setEnd(e.target.value); setOffset(0); }} className={fieldClass} />
        </div>
      </div>
      {badRange ? (
        <p role="alert" className="text-sm text-semantic-error">The last day is before the first.</p>
      ) : isLoading && !data ? (
        <MadronaLoader label="Loading payments…" />
      ) : error ? (
        <p role="alert" className="text-sm text-semantic-error">Could not load the payments: {(error as Error).message}</p>
      ) : data && (
        <>
          <dl aria-label={`Totals for ${period}`} className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6 mb-4">
            {PAYMENT_METHODS.map((m) => (
              <div key={m.value} className="border border-lichen rounded-lg p-3">
                <dt className="text-sm text-archive">{m.label}</dt>
                <dd className="text-lg font-medium text-ink">{formatMoney(data.totals.by_method[m.value], currency)}</dd>
              </div>
            ))}
            <div className="border border-lichen rounded-lg p-3">
              <dt className="text-sm text-archive">Waived</dt>
              <dd className="text-lg font-medium text-ink">{formatMoney(data.totals.waivers, currency)}</dd>
            </div>
            <div className="border border-lichen rounded-lg p-3">
              <dt className="text-sm text-archive">Cancelled</dt>
              <dd className="text-lg font-medium text-ink">{formatMoney(data.totals.cancellations, currency)}</dd>
            </div>
            {Number(data.totals.found ?? 0) > 0 && (
              <div className="border border-lichen rounded-lg p-3">
                <dt className="text-sm text-archive">Lost copies back</dt>
                <dd className="text-lg font-medium text-ink">{formatMoney(data.totals.found, currency)}</dd>
              </div>
            )}
            {Number(data.totals.refunds ?? 0) > 0 && (
              <div className="border border-lichen rounded-lg p-3">
                <dt className="text-sm text-archive">Given back</dt>
                <dd className="text-lg font-medium text-ink">{formatMoney(data.totals.refunds, currency)}</dd>
              </div>
            )}
            {Number(data.totals.set_off ?? 0) > 0 && (
              <div className="border border-lichen rounded-lg p-3">
                <dt className="text-sm text-archive">Owed back, put towards charges</dt>
                <dd className="text-lg font-medium text-ink">{formatMoney(data.totals.set_off, currency)}</dd>
              </div>
            )}
          </dl>
          <p className="text-sm text-ink mb-4">
            {period}: {formatMoney(data.totals.payments, currency)} paid in all; {formatMoney(data.totals.charged, currency)} charged.
            {Number(data.totals.refunds ?? 0) > 0 && data.totals.refunds_by_method && (
              <> Given back: {PAYMENT_METHODS.filter((m) => Number(data.totals.refunds_by_method?.[m.value] ?? 0) > 0)
                .map((m) => `${formatMoney(data.totals.refunds_by_method?.[m.value], currency)} by ${m.label.toLowerCase()}`).join(', ')}.</>
            )}
            {Number(data.totals.set_off ?? 0) > 0 && (
              <> {formatMoney(data.totals.set_off, currency)} owed back was put towards what was owed, no money changing hands.</>
            )}
          </p>
          {data.items.length === 0 ? (
            <p className="text-sm text-archive">Nothing paid, waived, cancelled or given back.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full">
                <caption className="sr-only">Payments, waivers, cancellations and refunds, {period}</caption>
                <thead className="bg-stone/50">
                  <tr>
                    <th scope="col" className={th}>When</th>
                    <th scope="col" className={th}>Patron</th>
                    <th scope="col" className={th}>What</th>
                    <th scope="col" className={th}>For</th>
                    <th scope="col" className={`${th} text-right`}>Amount</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-lichen">
                  {data.items.map((t) => (
                    <tr key={t.action_id} className="align-top">
                      <td className="px-4 py-3 text-ink">
                        {formatDateShort(t.created_at)}, {formatTime(t.created_at)}
                        {t.created_by && <span className="block text-sm text-archive">{t.created_by}</span>}
                      </td>
                      <td className="px-4 py-3 text-ink">
                        {!t.patron ? <span className="text-archive">A deleted patron</span> : canSeePatrons ? (
                          <Link to={`${base}/patrons/${t.patron.patron_id}`} className={`text-bark hover:text-copper-dark rounded ${focusRing}`}>{t.patron.display_name}</Link>
                        ) : t.patron.display_name}
                      </td>
                      <td className="px-4 py-3 text-ink">
                        {t.kind_label}{t.method_label ? ` by ${t.method_label.toLowerCase()}` : ''}
                        {t.reference && <span className="block text-sm text-archive">{t.reference}</span>}
                        {t.note && <span className="block text-sm text-archive">{t.note}</span>}
                      </td>
                      <td className="px-4 py-3 text-ink">
                        {chargeName({ kind_label: t.charge_label, description: t.charge_description })}
                        {t.title && <span className="block text-sm text-archive">{t.title}</span>}
                      </td>
                      <td className="px-4 py-3 text-ink text-right">{formatMoney(t.amount, currency)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <Pages offset={offset} total={data.total} onMove={setOffset} />
        </>
      )}
    </section>
  );
}

export default function LibraryFinesPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const [params] = useSearchParams();
  const patronId = params.get('patron');
  const { hasPermission } = usePermissions();
  const uid = useId();
  const canSeePatrons = hasPermission('library.patrons.view');
  const [show, setShow] = useState<Show>('owed');
  const [kind, setKind] = useState<LibraryChargeKind | 'all'>('all');
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    const t = setTimeout(() => { setDebounced(search.trim()); setOffset(0); }, 300);
    return () => clearTimeout(t);
  }, [search]);

  const { data: patron } = useQuery({
    queryKey: ['library-patron', orgId, patronId],
    queryFn: () => getLibraryPatron(orgId!, patronId!),
    enabled: !!orgId && !!patronId && canSeePatrons,
    retry: false,
  });
  const { data, isLoading, error } = useQuery({
    queryKey: [...libraryChargesQueryKey(orgId), patronId, show, kind, debounced, offset],
    queryFn: () => getLibraryCharges(orgId!, {
      patron_id: patronId || undefined, status: show, kind: kind === 'all' ? undefined : kind,
      q: debounced || undefined, limit: LIMIT, offset,
    }),
    enabled: !!orgId,
    placeholderData: keepPreviousData,
  });

  if (!orgId) return null;
  const base = `/organizations/${orgId}/library`;
  const charges = data?.items ?? [];
  const total = data?.total ?? 0;
  const currency = data?.currency ?? 'USD';

  return (
    <div className="max-w-6xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-3">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><Coins size={28} className="text-bark" /></div>
            <div>
              <h1 className="text-2xl font-semibold text-ink">
                Fines and charges{patronId && patron ? `: ${patron.display_name}` : ''}
              </h1>
              <p className="text-sm text-archive mt-0.5">
                {!data ? 'Loading…' : show === 'refund_due'
                  ? `${formatMoney(data.refund_due_total ?? '0.00', currency)} owed back on the ${formatNumber(total)} shown`
                  : `${formatMoney(data.outstanding_total, currency)} owed on the ${formatNumber(total)} shown`}
              </p>
            </div>
          </div>
          {patronId && (
            <div className="flex flex-wrap gap-2">
              {canSeePatrons && (
                <Link to={`${base}/patrons/${patronId}`} className={`btn btn-secondary min-h-[44px] flex items-center ${focusRing}`}>
                  Take a payment on their page
                </Link>
              )}
              <Link to="." className={`btn btn-tertiary min-h-[44px] flex items-center ${focusRing}`}>All charges</Link>
            </div>
          )}
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Overdue fines are charged when a late copy is checked in or its loan renewed, and lost copies when a loan is
          declared lost, as its fine policy says (on the{' '}
          <Link to={`${base}/circulation-rules`} className={linkClass}>Circulation rules</Link> page). Take payments, add
          charges, waive or cancel them, and give back what is owed back or put it towards what they owe, on the
          patron&apos;s page. The currency, and the most a patron may owe before they can&apos;t borrow, are in
          the{' '}
          <Link to={`${base}/settings`} className={linkClass}>library settings</Link>.
        </p>
      </div>

      <section aria-labelledby={`${uid}-charges`} className="mb-6">
        <h2 id={`${uid}-charges`} className="sr-only">Charges</h2>
        <div className="flex flex-wrap items-end gap-4 mb-4">
          <div>
            <label htmlFor={`${uid}-show`} className="block text-sm font-medium text-ink mb-1">Show</label>
            <select id={`${uid}-show`} value={show} onChange={(e) => { setShow(e.target.value as Show); setOffset(0); }} className={fieldClass}>
              {SHOWS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor={`${uid}-kind`} className="block text-sm font-medium text-ink mb-1">Charge</label>
            <select id={`${uid}-kind`} value={kind} onChange={(e) => { setKind(e.target.value as LibraryChargeKind | 'all'); setOffset(0); }} className={fieldClass}>
              {KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
            </select>
          </div>
          {!patronId && (
            <div className="flex-1 min-w-[14rem]">
              <label htmlFor={`${uid}-q`} className="block text-sm font-medium text-ink mb-1">Find</label>
              <input id={`${uid}-q`} type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Patron, card number, title, barcode" className={fieldClass} />
            </div>
          )}
        </div>

        {isLoading && !data ? (
          <div className="flex justify-center py-16"><MadronaLoader label="Loading charges…" /></div>
        ) : error ? (
          <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
            Could not load the charges: {(error as Error).message}
          </p>
        ) : charges.length === 0 ? (
          <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
            <h3 className="text-lg font-medium text-forest">{show === 'owed' ? 'Nothing owed' : show === 'refund_due' ? 'Nothing owed back' : 'No charges'}</h3>
            <p className="text-sm text-archive mt-1">{debounced || kind !== 'all' ? 'None of these.' : 'None yet.'}</p>
          </div>
        ) : (
          <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
            <table className="w-full">
              <caption className="sr-only">
                Charges{total > LIMIT ? `, showing ${offset + 1} to ${Math.min(offset + LIMIT, total)} of ${total}` : ''}
              </caption>
              <thead className="bg-stone/50">
                <tr>
                  <th scope="col" className={th}>Charge</th>
                  <th scope="col" className={th}>Patron</th>
                  <th scope="col" className={th}>Charged</th>
                  <th scope="col" className={`${th} text-right`}>Amount</th>
                  <th scope="col" className={`${th} text-right`}>Owed</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-lichen">
                {charges.map((c) => {
                  const about = chargeAbout(c);
                  return (
                    <tr key={c.charge_id} className="align-top">
                      <th scope="row" className="px-4 py-3 text-left font-normal text-ink">
                        <span className="font-medium">{chargeName(c)}</span>
                        {about && (
                          c.bib_record_id ? (
                            <Link to={`${base}/${c.bib_record_id}`} className={`block text-sm text-bark hover:text-copper-dark rounded ${focusRing}`}>{about}</Link>
                          ) : <span className="block text-sm text-archive">{about}</span>
                        )}
                        {c.barcode && <span className="block text-sm text-archive">Barcode {c.barcode}</span>}
                      </th>
                      <td className="px-4 py-3 text-ink">
                        {!c.patron ? <span className="text-archive">A deleted patron</span> : (
                          <>
                            {canSeePatrons ? (
                              <Link to={`${base}/patrons/${c.patron.patron_id}`} className={`text-bark hover:text-copper-dark rounded ${focusRing}`}>
                                {c.patron.display_name}
                              </Link>
                            ) : c.patron.display_name}
                            {c.patron.card_number && <span className="block text-sm text-archive">Card {c.patron.card_number}</span>}
                          </>
                        )}
                      </td>
                      <td className="px-4 py-3 text-ink">
                        {formatDateShort(c.created_at)}
                        {c.created_by && <span className="block text-sm text-archive">{c.created_by}</span>}
                      </td>
                      <td className="px-4 py-3 text-ink text-right">{formatMoney(c.amount, currency)}</td>
                      <td className="px-4 py-3 text-right">
                        {c.status === 'owed' ? (
                          <span className="text-semantic-error font-medium">{formatMoney(c.outstanding, currency)}</span>
                        ) : <span className="text-archive">Settled</span>}
                        {Number(c.paid) > 0 && <span className="block text-sm text-archive">Paid {formatMoney(c.paid, currency)}</span>}
                        {Number(c.waived) > 0 && <span className="block text-sm text-archive">Waived {formatMoney(c.waived, currency)}</span>}
                        {Number(c.cancelled) > 0 && <span className="block text-sm text-archive">Cancelled {formatMoney(c.cancelled, currency)}</span>}
                        {Number(c.found ?? 0) > 0 && <span className="block text-sm text-archive">Copy came back: {formatMoney(c.found, currency)} no longer owed</span>}
                        {Number(c.refund_due ?? 0) > 0 && <span className="block text-sm text-ink font-medium">{formatMoney(c.refund_due, currency)} owed back</span>}
                        {Number(c.refunded ?? 0) > 0 && <span className="block text-sm text-archive">Given back {formatMoney(c.refunded, currency)}</span>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <Pages offset={offset} total={total} onMove={setOffset} />
      </section>

      <Takings orgId={orgId} canSeePatrons={canSeePatrons} />
    </div>
  );
}
