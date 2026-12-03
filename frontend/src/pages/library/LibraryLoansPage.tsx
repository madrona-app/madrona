/**
 * LibraryLoansPage — the loans desk.
 *
 * Route: /organizations/:orgId/library/loans
 *         (?patron=<id> lends to, and lists the loans of, that patron)
 *
 * Check a copy out by scanning a card and a barcode, check one in by its
 * barcode, and see the loans: open ones by due date, overdue first, with
 * renew and check in; overdue ones; returned ones. Whether and for how long
 * a copy is lent comes from the circulation rules. A copy checked in that a
 * hold is waiting for is put aside for it: the desk is told to take it to
 * the hold shelf, for whom, and until when. A copy that isn't coming back
 * may be declared lost: the loan ends and the patron is charged as its fine
 * policy says; if it turns up, checking it in finds it and says what was
 * refunded. Seeing loans takes library.circulation.view; lending,
 * renewing, checking in and declaring lost library.circulation.edit.
 */
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeftRight, BarChart3, Scale } from 'lucide-react';
import {
  checkInLibraryCopy,
  checkInLibraryLoan,
  checkOutLibraryLoan,
  declareLibraryLoanLost,
  getLibraryLoans,
  getLibraryPatron,
  renewLibraryLoan,
  type LibraryFastAdded,
  type LibraryLoan,
  NO_SUCH_COPY,
  type LoanStatusFilter,
} from '../../lib/api/library';
import { formatDateShort, formatNumber, formatTime } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { copyLabel } from '../../components/library/libraryRequests';
import { holdShelfNotice, shelvingNotice } from '../../components/library/holdText';
import {
  finedText, fineSoFarText, formatMoney, foundText, lostChargedText, lostFeesLines, lostOnText, lostRefundText, overdueText,
} from '../../components/library/fineText';
import ConfirmDialog from '../../components/ConfirmDialog';
import FastAdd from '../../components/library/FastAdd';

const LIMIT = 25;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const th = 'px-4 py-3 text-left text-sm font-medium text-ink';

const SHOW: { value: LoanStatusFilter; label: string }[] = [
  { value: 'open', label: 'On loan' },
  { value: 'overdue', label: 'Overdue' },
  { value: 'returned', label: 'Checked in' },
  { value: 'lost', label: 'Lost' },
  { value: 'all', label: 'All' },
];

function CheckOut({ orgId, patronId, onLent, canFastAdd = false }: {
  orgId: string; patronId: string | null; onLent: (loan: LibraryLoan) => void; canFastAdd?: boolean;
}) {
  const uid = useId();
  const [card, setCard] = useState('');
  const [barcode, setBarcode] = useState('');
  // A barcode no copy has, which staff may add quickly and lend.
  const [unknown, setUnknown] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const cardRef = useRef<HTMLInputElement>(null);
  const barcodeRef = useRef<HTMLInputElement>(null);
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
    setUnknown(null);
    try {
      await lend(barcode.trim());
    } catch (err) {
      const message = (err as Error).message;
      setError(message);
      if (canFastAdd && message.includes(NO_SUCH_COPY)) setUnknown(barcode.trim());
    } finally {
      setSaving(false);
    }
  };

  const lend = async (code: string) => {
    const loan = await checkOutLibraryLoan(orgId, {
      ...(forPatron ? { patron_id: forPatron.patron_id } : { card_number: card.trim() }),
      barcode: code,
    });
    setBarcode('');
    onLent(loan);
    // The same patron often borrows several: keep the card, scan the next copy.
    barcodeRef.current?.focus();
  };

  // Added at the desk: lend it now. If the loan is refused (the patron is
  // blocked, say), the copy stays added and the desk says why.
  const added = async (copy: LibraryFastAdded) => {
    setUnknown(null);
    setError('');
    try {
      await lend(copy.barcode);
    } catch (err) {
      setError(`${copy.barcode} was added, but not lent: ${(err as Error).message}`);
    }
  };

  return (
    <div>
    <form onSubmit={(e) => void submit(e)} noValidate aria-labelledby={`${uid}-title`} className="bg-parchment border border-lichen rounded-lg px-6 py-4">
      <h2 id={`${uid}-title`} className="text-lg font-medium text-ink mb-3">Check out{forPatron ? ` to ${forPatron.display_name}` : ''}</h2>
      {forPatron?.blocked && <p className="mb-3 text-sm text-semantic-error">{forPatron.display_name} is blocked, so they can&apos;t borrow until the block ends or is lifted.</p>}
      {error && <p role="alert" className="mb-3 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{error}</p>}
      <div className="grid gap-4 sm:grid-cols-2">
        {!forPatron && (
          <div>
            <label htmlFor={`${uid}-card`} className="block text-sm font-medium text-ink mb-1">Card number</label>
            <input id={`${uid}-card`} ref={cardRef} value={card} onChange={(e) => setCard(e.target.value)} autoComplete="off" className={fieldClass} />
          </div>
        )}
        <div>
          <label htmlFor={`${uid}-barcode`} className="block text-sm font-medium text-ink mb-1">Barcode</label>
          <input id={`${uid}-barcode`} ref={barcodeRef} value={barcode} onChange={(e) => setBarcode(e.target.value)} autoComplete="off" className={fieldClass} />
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-3 mt-4">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>{saving ? 'Lending…' : 'Check out'}</button>
        {forPatron ? (
          <Link to="." className={`text-sm text-bark hover:text-copper-dark rounded ${focusRing}`}>Lend to someone else</Link>
        ) : card && (
          <button type="button" onClick={() => { setCard(''); cardRef.current?.focus(); }} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Next patron</button>
        )}
      </div>
    </form>
    {unknown && (
      <FastAdd orgId={orgId} barcode={unknown} onAdded={added}
        onCancel={() => { setUnknown(null); barcodeRef.current?.focus(); }} />
    )}
    </div>
  );
}

function CheckIn({ orgId, onBack }: { orgId: string; onBack: (loan: LibraryLoan) => void }) {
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
      onBack(await checkInLibraryCopy(orgId, { barcode: barcode.trim() }));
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
      <h2 id={`${uid}-title`} className="text-lg font-medium text-ink mb-3">Check in</h2>
      {error && <p role="alert" className="mb-3 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{error}</p>}
      <div>
        <label htmlFor={`${uid}-barcode`} className="block text-sm font-medium text-ink mb-1">Barcode</label>
        <input id={`${uid}-barcode`} ref={ref} value={barcode} onChange={(e) => setBarcode(e.target.value)} autoComplete="off" className={fieldClass} />
      </div>
      <button type="submit" disabled={saving} className={`btn btn-secondary min-h-[44px] mt-4 ${focusRing}`}>{saving ? 'Checking in…' : 'Check in'}</button>
    </form>
  );
}

/** "Due 21 Dec 2026", with the time for loans by the hour. */
function dueText(loan: LibraryLoan): string {
  const hourly = !(new Date(loan.due_at).getHours() === 23 && new Date(loan.due_at).getMinutes() === 59);
  return `${formatDateShort(loan.due_at)}${hourly ? `, ${formatTime(loan.due_at)}` : ''}`;
}

/** Back after it was due. (``overdue`` is for open loans only.) */
function cameBackLate(loan: LibraryLoan): boolean {
  return !!loan.returned_at && new Date(loan.returned_at) > new Date(loan.due_at);
}

export default function LibraryLoansPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const [params] = useSearchParams();
  const patronId = params.get('patron');
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const canAct = hasPermission('library.circulation.edit');
  const canSeePatrons = hasPermission('library.patrons.view');
  const [show, setShow] = useState<LoanStatusFilter>('open');
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [offset, setOffset] = useState(0);
  const [said, setSaid] = useState('');
  const [notice, setNotice] = useState('');
  const [failure, setFailure] = useState('');
  const [losing, setLosing] = useState<LibraryLoan | null>(null);

  useEffect(() => {
    const t = setTimeout(() => { setDebounced(search.trim()); setOffset(0); }, 300);
    return () => clearTimeout(t);
  }, [search]);

  const { data, isLoading, error } = useQuery({
    queryKey: ['library-loans', orgId, show, debounced, patronId, offset],
    queryFn: () => getLibraryLoans(orgId!, {
      status: show, q: debounced || undefined, patron_id: patronId || undefined, limit: LIMIT, offset,
    }),
    enabled: !!orgId,
    placeholderData: keepPreviousData,
  });
  const { data: counts } = useQuery({
    queryKey: ['library-loans', orgId, 'counts'],
    queryFn: async () => {
      const [open, overdue] = await Promise.all([
        getLibraryLoans(orgId!, { status: 'open', limit: 1 }),
        getLibraryLoans(orgId!, { status: 'overdue', limit: 1 }),
      ]);
      return { open: open.total, overdue: overdue.total };
    },
    enabled: !!orgId,
  });

  if (!orgId) return null;
  const base = `/organizations/${orgId}/library`;
  const loans = data?.items ?? [];
  const total = data?.total ?? 0;
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['library-loans', orgId] });
  const done = (message: string, shown = '') => {
    setFailure('');
    setSaid(message);
    setNotice(shown);
    void refresh();
    if (shown) void queryClient.invalidateQueries({ queryKey: ['library-holds', orgId] });
  };
  /** A copy back that a hold wants goes to the hold shelf, and a fine
   * charged is for the desk to tell the patron: both said where the desk can
   * see them. */
  const backFor = (loan: LibraryLoan, message: string) => {
    const hold = loan.put_aside_for;
    const shown = [
      loan.found ? foundText(loan.found, copyLabel(loan.item)) : '',
      loan.charged ? finedText(loan.charged) : '',
      hold ? `${copyLabel(loan.item)}: ${holdShelfNotice(hold)}` : '',
    ].filter(Boolean).join(' ');
    if (!shown) return done(message);
    done(`${message} ${shown}`, shown);
  };
  const act = async (work: () => Promise<LibraryLoan>, message: (loan: LibraryLoan) => string) => {
    setFailure('');
    try {
      done(message(await work()));
    } catch (err) {
      setFailure((err as Error).message);
    }
  };
  const declareLost = async () => {
    const row = losing;
    setLosing(null);
    if (!row) return;
    setFailure('');
    try {
      const loan = await declareLibraryLoanLost(orgId, row.loan_id);
      const shown = [
        `Declared lost: ${copyLabel(loan.item)}${loan.patron ? `, lent to ${loan.patron.display_name}` : ''}.`,
        loan.charged ? finedText(loan.charged) : '',
        lostChargedText(loan.charged_lost ?? []),
      ].filter(Boolean).join(' ');
      done(shown, shown);
      void queryClient.invalidateQueries({ queryKey: ['library-charges', orgId] });
    } catch (err) {
      setFailure((err as Error).message);
    }
  };
  const checkInRow = async (row: LibraryLoan) => {
    setFailure('');
    try {
      const loan = await checkInLibraryLoan(orgId, row.loan_id);
      backFor(loan, `Checked in: ${copyLabel(loan.item)}.`);
    } catch (err) {
      setFailure((err as Error).message);
    }
  };

  return (
    <div className="max-w-6xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-3">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><ArrowLeftRight size={28} className="text-bark" /></div>
            <div>
              <h1 className="text-2xl font-semibold text-ink">Loans</h1>
              <p className="text-sm text-archive mt-0.5">
                {counts ? `${formatNumber(counts.open)} on loan · ${formatNumber(counts.overdue)} overdue` : 'Loading…'}
              </p>
            </div>
          </div>
          {hasPermission('library.circulation.view') && (
            <div className="flex flex-wrap gap-3">
              <Link to={`${base}/loans/statistics`} className={`btn btn-tertiary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
                <BarChart3 size={18} aria-hidden="true" />
                Statistics
              </Link>
              <Link to={`${base}/circulation-rules`} className={`btn btn-tertiary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
                <Scale size={18} aria-hidden="true" />
                Circulation rules
              </Link>
            </div>
          )}
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Copies lent to patrons. The circulation rules decide whether a copy can be lent, for how long and how often it
          can be renewed. Due dates by the day end at 23:59.
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 mb-4 text-semantic-error">{failure}</p>}
      {notice && (
        <div className="bg-semantic-success/10 border border-semantic-success/30 rounded-lg p-4 mb-4 flex flex-wrap items-center justify-between gap-3">
          <p className="text-ink font-medium">{notice}</p>
          <button type="button" onClick={() => setNotice('')} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Done</button>
        </div>
      )}

      {canAct && (
        <div className="grid gap-4 lg:grid-cols-[2fr_1fr] mb-6">
          <CheckOut
            key={patronId ?? 'desk'}
            orgId={orgId}
            patronId={patronId}
            canFastAdd={hasPermission('library.create')}
            onLent={(loan) => {
              const message = `Checked out: ${copyLabel(loan.item)}, to ${loan.patron?.display_name ?? 'the patron'}, due ${dueText(loan)}.`;
              const other = loan.other_copy_now ? `The copy put aside for them before: ${shelvingNotice(loan.other_copy_now)}` : '';
              done(other ? `${message} ${other}` : message, other);
            }}
          />
          <CheckIn orgId={orgId} onBack={(loan) => backFor(loan, `Checked in: ${copyLabel(loan.item)}${cameBackLate(loan) ? ' (it was overdue)' : ''}.`)} />
        </div>
      )}

      <div className="flex flex-wrap items-end gap-4 mb-4">
        <div>
          <label htmlFor={`${uid}-show`} className="block text-sm font-medium text-ink mb-1">Show</label>
          <select id={`${uid}-show`} value={show} onChange={(e) => { setShow(e.target.value as LoanStatusFilter); setOffset(0); }} className={fieldClass}>
            {SHOW.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
        </div>
        <div className="grow max-w-md">
          <label htmlFor={`${uid}-search`} className="block text-sm font-medium text-ink mb-1">Search loans</label>
          <input id={`${uid}-search`} type="search" value={search} onChange={(e) => setSearch(e.target.value)} aria-describedby={`${uid}-search-hint`} className={fieldClass} />
          <p id={`${uid}-search-hint`} className="text-xs text-archive mt-1">A patron’s name or card number, a barcode, or a title.</p>
        </div>
      </div>

      {isLoading && !data ? (
        <div className="flex justify-center py-16"><MadronaLoader label="Loading loans…" /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">Could not load loans: {(error as Error).message}</p>
      ) : loans.length === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
          <h2 className="text-lg font-medium text-forest">{show === 'overdue' ? 'Nothing is overdue' : 'No loans'}</h2>
        </div>
      ) : (
        <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
          <table className="w-full">
            <caption className="sr-only">Loans{total > LIMIT ? `, showing ${offset + 1} to ${Math.min(offset + LIMIT, total)} of ${total}` : ''}</caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className={th}>Copy</th>
                <th scope="col" className={th}>Patron</th>
                <th scope="col" className={th}>{show === 'returned' ? 'Checked in' : show === 'lost' ? 'Declared lost' : 'Due'}</th>
                <th scope="col" className={th}>Renewed</th>
                {canAct && <th scope="col" className={th}><span className="sr-only">Actions</span></th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {loans.map((loan) => {
                const copy = copyLabel(loan.item);
                return (
                  <tr key={loan.loan_id} className="align-top">
                    <th scope="row" className="px-4 py-3 text-left font-normal">
                      {loan.item ? (
                        <Link to={`${base}/${loan.item.bib_record_id}`} className={`text-bark hover:text-copper-dark font-medium rounded ${focusRing}`}>{copy}</Link>
                      ) : <span className="text-archive">{copy}</span>}
                      {loan.item?.barcode && <span className="block text-sm text-archive">Barcode {loan.item.barcode}</span>}
                      {loan.loan_policy && <span className="block text-sm text-archive">{loan.loan_policy.name}</span>}
                    </th>
                    <td className="px-4 py-3 text-ink">
                      {!loan.patron ? <span className="text-archive">{loan.anonymized ? 'Patron not kept' : 'A deleted patron'}</span> : canSeePatrons ? (
                        <Link to={`${base}/patrons/${loan.patron.patron_id}`} className={`text-bark hover:text-copper-dark rounded ${focusRing}`}>{loan.patron.display_name}</Link>
                      ) : loan.patron.display_name}
                      {loan.patron?.card_number && <span className="block text-sm text-archive">Card {loan.patron.card_number}</span>}
                      {loan.patron?.blocked && !loan.returned_at && <span className="block text-sm text-semantic-error">Blocked: can&apos;t renew</span>}
                    </td>
                    <td className="px-4 py-3 text-ink">
                      {loan.lost_at && show !== 'lost' && (
                        <span className="block text-sm font-medium text-semantic-error">
                          {loan.lost_automatically ? 'Declared lost automatically' : 'Declared lost'}
                        </span>
                      )}
                      {loan.returned_at ? formatDateShort(loan.returned_at) : dueText(loan)}
                      {loan.lost_automatically && show === 'lost' && <span className="block text-sm text-archive">Automatically</span>}
                      {loan.found_at && <span className="block text-sm text-archive">Came back {formatDateShort(loan.found_at)}</span>}
                      {loan.overdue && <span className="block text-sm font-medium text-semantic-error">Overdue</span>}
                      {loan.overdue && loan.lost_on && <span className="block text-sm text-archive">{lostOnText(loan.lost_on)}</span>}
                      {loan.fine_so_far && <span className="block text-sm text-archive">{fineSoFarText(loan.fine_so_far)}</span>}
                      {loan.lent_at_self_check && (
                        <span className="block text-sm text-archive">Lent at {loan.lent_at_self_check}</span>
                      )}
                      {loan.returned_at && !loan.lost_at && loan.returned_at_self_check && (
                        <span className="block text-sm text-archive">Checked in at {loan.returned_at_self_check}</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-ink">
                      {loan.loan_policy ? `${loan.renewals} of ${loan.loan_policy.max_renewals}` : loan.renewals}
                    </td>
                    {canAct && (
                      <td className="px-4 py-3">
                        {!loan.returned_at && (
                          <div className="flex flex-wrap gap-2">
                            <button
                              type="button"
                              onClick={() => void act(() => renewLibraryLoan(orgId, loan.loan_id), (l) => `Renewed: ${copyLabel(l.item)}, due ${dueText(l)}.${l.charged ? ` ${finedText(l.charged)}` : ''}`)}
                              aria-label={`Renew ${copy}`}
                              className={`btn btn-secondary min-h-[44px] ${focusRing}`}
                            >
                              Renew
                            </button>
                            <button
                              type="button"
                              onClick={() => void checkInRow(loan)}
                              aria-label={`Check in ${copy}`}
                              className={`btn btn-tertiary min-h-[44px] ${focusRing}`}
                            >
                              Check in
                            </button>
                            <button
                              type="button"
                              onClick={() => setLosing(loan)}
                              aria-label={`Declare ${copy} lost`}
                              className={`btn btn-tertiary min-h-[44px] ${focusRing}`}
                            >
                              Declare lost
                            </button>
                          </div>
                        )}
                        {loan.lost_at && !loan.found_at && (
                          <button
                            type="button"
                            onClick={() => void checkInRow(loan)}
                            aria-label={`${copy} came back: check it in`}
                            className={`btn btn-tertiary min-h-[44px] ${focusRing}`}
                          >
                            It came back
                          </button>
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

      {data && total > LIMIT && (
        <nav aria-label="Loan pages" className="mt-6 flex items-center justify-between">
          <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Previous</button>
          <span className="text-sm text-archive">{`${offset + 1}–${Math.min(offset + LIMIT, total)} of ${total}`}</span>
          <button type="button" disabled={offset + LIMIT >= total} onClick={() => setOffset(offset + LIMIT)} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Next</button>
        </nav>
      )}

      <ConfirmDialog
        isOpen={losing !== null}
        onClose={() => setLosing(null)}
        onConfirm={() => void declareLost()}
        title={losing ? `Declare ${copyLabel(losing.item)} lost?` : 'Declare this copy lost?'}
        message={losing ? <LostMessage loan={losing} /> : ''}
        confirmText="Declare lost"
        confirmStyle="danger"
      />
    </div>
  );
}

/** What declaring a loan lost will do, for the dialog. */
function LostMessage({ loan }: { loan: LibraryLoan }) {
  const fees = loan.lost_fees;
  const who = loan.patron?.display_name ?? 'The patron';
  return (
    <div className="space-y-2">
      <p>The loan ends and the copy is marked lost.</p>
      {loan.fine_so_far && Number(loan.fine_so_far.amount) > 0 && (
        <p>
          {who} is fined {formatMoney(loan.fine_so_far.amount, loan.fine_so_far.currency)} for it being{' '}
          {overdueText(loan.fine_so_far.units, loan.fine_so_far.unit)}.
        </p>
      )}
      {fees ? (
        <>
          <p>{who} will be charged:</p>
          <ul className="list-disc pl-5">{lostFeesLines(fees).map((line) => <li key={line}>{line}</li>)}</ul>
          <p>{lostRefundText(fees)} Check it in if it turns up.</p>
        </>
      ) : (
        <p>Its fine policy charges nothing for a lost copy. Check it in if it turns up.</p>
      )}
    </div>
  );
}
