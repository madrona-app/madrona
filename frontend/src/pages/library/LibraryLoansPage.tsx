/**
 * LibraryLoansPage — the loans desk.
 *
 * Route: /organizations/:orgId/library/loans
 *         (?patron=<id> lends to, and lists the loans of, that patron)
 *
 * Check copies out and in with a scanner (DeskCheckOut, DeskCheckIn), and
 * see the loans, or one patron's: open ones by due date, overdue first, with
 * renew and check in; overdue ones; returned ones. Whether and for how long
 * a copy is lent comes from the circulation rules. A copy checked in that a
 * hold is waiting for is put aside for it: the desk is told to take it to
 * the hold shelf, for whom, and until when. A copy that isn't coming back
 * may be declared lost: the loan ends and the patron is charged as its fine
 * policy says; if it turns up, checking it in finds it and says what was
 * refunded. Seeing loans takes library.circulation.view; lending,
 * renewing, checking in and declaring lost library.circulation.edit.
 */
import { useEffect, useId, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeftRight, BarChart3, Scale } from 'lucide-react';
import {
  checkInLibraryLoan,
  declareLibraryLoanLost,
  getLibraryLoans,
  renewLibraryLoan,
  type LibraryLoan,
  type LoanStatusFilter,
} from '../../lib/api/library';
import { formatDateShort, formatNumber } from '@/lib/formatters';
import { dueText } from '../../lib/libraryDates';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { copyLabel } from '../../components/library/libraryRequests';
import {
  finedText, fineSoFarText, formatMoney, lostChargedText, lostFeesLines, lostOnText, lostRefundText, overdueText,
} from '../../components/library/fineText';
import ConfirmDialog from '../../components/ConfirmDialog';
import DeskCheckIn from '../../components/library/desk/DeskCheckIn';
import DeskCheckOut from '../../components/library/desk/DeskCheckOut';
import { backOutcome, outcomeText } from '../../components/library/desk/deskText';
import { useDeskPatron } from '../../components/library/desk/useDeskPatron';
import { button, fieldClass, focusRing, linkClass } from '../../components/library/libraryStyles';

const LIMIT = 25;
const th = 'px-4 py-3 text-left text-sm font-medium text-ink';

const SHOW: { value: LoanStatusFilter; label: string }[] = [
  { value: 'open', label: 'On loan' },
  { value: 'overdue', label: 'Overdue' },
  { value: 'returned', label: 'Checked in' },
  { value: 'lost', label: 'Lost' },
  { value: 'all', label: 'All' },
];

export default function LibraryLoansPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const [params, setParams] = useSearchParams();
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
  // What came of the last thing done to a loan listed.
  const [said, setSaid] = useState('');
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
    // The page before, meanwhile; never another patron's loans.
    placeholderData: (before, query) => (query?.queryKey[4] === patronId ? before : undefined),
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

  const { data: patron } = useDeskPatron(orgId, patronId);

  if (!orgId) return null;
  const base = `/organizations/${orgId}/library`;
  const loans = data?.items ?? [];
  const total = data?.total ?? 0;
  const refresh = async () => {
    // What was asked for before the change isn't waited for.
    await queryClient.cancelQueries({ queryKey: ['library-loans', orgId] });
    void queryClient.invalidateQueries({ queryKey: ['library-loans', orgId] });
    void queryClient.invalidateQueries({ queryKey: ['library-holds', orgId] });
  };
  const act = async (work: () => Promise<LibraryLoan>, message: (loan: LibraryLoan) => string) => {
    setFailure('');
    setSaid('');
    try {
      setSaid(message(await work()));
      void refresh();
    } catch (err) {
      setFailure((err as Error).message);
    }
  };
  const choosePatron = (id: string | null) => {
    setOffset(0);
    setSearch('');
    setDebounced('');
    setSaid('');
    setFailure('');
    setParams(id ? { patron: id } : {}, { replace: true });
  };
  const declareLost = async () => {
    const row = losing;
    setLosing(null);
    if (!row) return;
    await act(() => declareLibraryLoanLost(orgId, row.loan_id), (loan) => [
      `Declared lost: ${copyLabel(loan.item)}${loan.patron ? `, lent to ${loan.patron.display_name}` : ''}.`,
      loan.charged ? finedText(loan.charged) : '',
      lostChargedText(loan.charged_lost ?? []),
    ].filter(Boolean).join(' '));
    void queryClient.invalidateQueries({ queryKey: ['library-charges', orgId] });
  };
  const checkInRow = (row: LibraryLoan) => act(
    () => checkInLibraryLoan(orgId, row.loan_id), (loan) => outcomeText(backOutcome(loan)),
  );

  return (
    <div className="max-w-6xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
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
              <Link to={`${base}/loans/statistics`} className={button.tertiary}>
                <BarChart3 size={18} aria-hidden="true" />
                Statistics
              </Link>
              <Link to={`${base}/circulation-rules`} className={button.tertiary}>
                <Scale size={18} aria-hidden="true" />
                Circulation rules
              </Link>
            </div>
          )}
        </div>
      </div>

      {canAct && (
        <div className="grid gap-4 lg:grid-cols-[3fr_2fr] items-start mb-6">
          <DeskCheckOut
            orgId={orgId}
            patronId={patronId}
            onPatron={choosePatron}
            onLent={() => void refresh()}
            canFastAdd={hasPermission('library.create')}
            canSeePatrons={canSeePatrons}
          />
          <DeskCheckIn orgId={orgId} onBack={() => void refresh()} />
        </div>
      )}

      <h2 className="text-lg font-medium text-ink mb-3">
        {patronId ? `${patron?.display_name ?? 'The patron'}: loans` : 'All loans'}
      </h2>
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

      <p role="status" className={said ? 'bg-semantic-success/10 border border-semantic-success/40 rounded-lg p-4 mb-4 font-medium text-ink' : 'sr-only'}>{said}</p>
      {failure && <p role="alert" className="bg-semantic-error/10 border border-semantic-error/40 rounded-lg p-4 mb-4 text-semantic-error">{failure}</p>}

      {isLoading && !data ? (
        <div className="flex justify-center py-16"><MadronaLoader label="Loading loans…" /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">Could not load loans: {(error as Error).message}</p>
      ) : loans.length === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
          <h3 className="text-lg font-medium text-forest">{show === 'overdue' ? 'Nothing is overdue' : show === 'open' ? 'Nothing is on loan' : 'No loans'}</h3>
        </div>
      ) : (
        <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
          <table className="w-full">
            <caption className="sr-only">Loans{total > LIMIT ? `, showing ${offset + 1} to ${Math.min(offset + LIMIT, total)} of ${total}` : ''}</caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className={th}>Copy</th>
                {!patronId && <th scope="col" className={th}>Patron</th>}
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
                        <Link to={`${base}/${loan.item.bib_record_id}`} className={`text-copper-dark hover:text-ink font-medium rounded ${focusRing}`}>{copy}</Link>
                      ) : <span className="text-archive">{copy}</span>}
                      {loan.item?.barcode && <span className="block text-sm text-archive">Barcode {loan.item.barcode}</span>}
                      {loan.loan_policy && <span className="block text-sm text-archive">{loan.loan_policy.name}</span>}
                    </th>
                    {!patronId && (
                      <td className="px-4 py-3 text-ink">
                        {!loan.patron ? <span className="text-archive">{loan.anonymized ? 'Patron not kept' : 'A deleted patron'}</span> : canSeePatrons ? (
                          <Link to={`${base}/patrons/${loan.patron.patron_id}`} className={`text-copper-dark hover:text-ink rounded ${focusRing}`}>{loan.patron.display_name}</Link>
                        ) : loan.patron.display_name}
                        {loan.patron?.card_number && <span className="block text-sm text-archive">Card {loan.patron.card_number}</span>}
                        {loan.patron?.blocked && !loan.returned_at && <span className="block text-sm text-semantic-error">Blocked: can&apos;t renew</span>}
                      </td>
                    )}
                    <td className="px-4 py-3 text-ink">
                      {loan.lost_at && show !== 'lost' && (
                        <span className="block text-sm font-medium text-semantic-error">
                          {loan.lost_automatically ? 'Declared lost automatically' : 'Declared lost'}
                        </span>
                      )}
                      {loan.returned_at ? formatDateShort(loan.returned_at) : dueText(loan.due_on, loan.due_time)}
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
                              onClick={() => void act(() => renewLibraryLoan(orgId, loan.loan_id), (l) => `Renewed: ${copyLabel(l.item)}, due ${dueText(l.due_on, l.due_time)}.${l.charged ? ` ${finedText(l.charged)}` : ''}`)}
                              aria-label={`Renew ${copy}`}
                              className={button.secondary}
                            >
                              Renew
                            </button>
                            <button
                              type="button"
                              onClick={() => void checkInRow(loan)}
                              aria-label={`Check in ${copy}`}
                              className={button.tertiary}
                            >
                              Check in
                            </button>
                            <button
                              type="button"
                              onClick={() => setLosing(loan)}
                              aria-label={`Declare ${copy} lost`}
                              className={`min-h-[44px] px-2 ${linkClass}`}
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
                            className={button.tertiary}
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
          <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))} className={button.secondary}>Previous</button>
          <span className="text-sm text-archive">{`${offset + 1}–${Math.min(offset + LIMIT, total)} of ${total}`}</span>
          <button type="button" disabled={offset + LIMIT >= total} onClick={() => setOffset(offset + LIMIT)} className={button.secondary}>Next</button>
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
