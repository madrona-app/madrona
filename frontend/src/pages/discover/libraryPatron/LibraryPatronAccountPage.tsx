/**
 * LibraryPatronAccountPage — a signed-in patron's account in the public
 * catalog.
 *
 * Route: /c/:orgSlug/library/patron/account
 *
 * What they have on loan and when it is due, with Renew where the library
 * lets patrons renew here; their holds (their place in the queue, a copy
 * ready to collect and by when), with Cancel where they may place holds
 * here; their reading-room requests, with Cancel on one the library hasn't
 * fetched yet; what they owe the library, paid there; choosing their PIN,
 * where the library lets patrons sign in with one; and Sign out. It also
 * says if they can't do those now: a registration that has ended, a block,
 * with what the library tells them, or owing the library its limit.
 * Every action is checked again by the server (routers/discover_library_patron.py).
 *
 * Focus stays with the patron through each action (lib/focusWhenLost.ts):
 * a renewed loan keeps it on its title once it can't be renewed again, a
 * cancelled hold leaves it on the Holds heading, a form takes it and gives it
 * back.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  cancelMyLibraryHold,
  chooseMyLibraryPatronPin,
  getMyLibraryCharges,
  getMyLibraryHolds,
  getMyLibraryLoans,
  getMyLibraryRequests,
  libraryPatronSignOut,
  renewMyLibraryLoan,
  signInServiceUrl,
  unlinkMySignInService,
  type LibraryPatronFeatures,
  type LibraryPatronSignedInWith,
  type LibrarySignInService,
  type MyLibraryHold,
  type MyLibraryLoan,
} from '../../../lib/api/discoverLibraryPatron';
import { ApiError } from '../../../lib/apiClient';
import { formatDayShort } from '@/lib/formatters';
import { dueText } from '../../../lib/libraryDates';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { PatronPageLayout } from './PatronPageLayout';
import { firstField, useFocusWhenLost } from '../../../lib/focusWhenLost';
import { MyRequests } from './MyRequests';
import { myChargesKey, myHoldsKey, myLoansKey, myRequestsKey, patronSessionKey } from './useLibraryPatronSession';
import { formatMoney, lostOnForPatron } from '../../../components/library/fineText';
import { pinProblem } from '../../../components/library/pinText';
import { cannotRequest, PATRON_LINK_CLASS, patronDoings, patronPath, serviceErrorText } from './patronText';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const sectionHeading = 'text-lg font-semibold text-forest mb-2';

/** Tells the page what happened: said in the live region, or shown as an alert. */
type Report = { said: (text: string) => void; failed: (text: string) => void };

function Title({ orgSlug, title, recordId, copy }: {
  orgSlug: string; title: string | null; recordId: string | null; copy: string | null;
}) {
  const name = title ?? 'An item no longer in the catalog';
  return (
    <>
      {recordId ? (
        <Link to={`/c/${orgSlug}/library/${recordId}`} className={PATRON_LINK_CLASS}>{name}</Link>
      ) : <span className="text-ink">{name}</span>}
      {copy && <span className="text-archive">{`, ${copy}`}</span>}
    </>
  );
}

function Loans({ orgSlug, features, loans, cannotRenew, explained, report }: {
  orgSlug: string;
  features: LibraryPatronFeatures;
  loans: MyLibraryLoan[];
  cannotRenew: string | null;
  /** The page says why already (their registration, a block). */
  explained: boolean;
  report: Report;
}) {
  const queryClient = useQueryClient();
  const [renewing, setRenewing] = useState<string | null>(null);
  const [renewed, setRenewed] = useState<string | null>(null);
  const listRef = useRef<HTMLUListElement>(null);
  // A last renewal takes its button away: focus goes to the loan's title.
  useFocusWhenLost(loans, () => {
    const row = renewed ? listRef.current?.querySelector<HTMLElement>(`[data-loan="${renewed}"]`) : null;
    return row?.querySelector<HTMLElement>('button, a') ?? row;
  });

  const renew = async (loan: MyLibraryLoan) => {
    if (renewing) return;
    const title = loan.title ?? 'the item';
    setRenewing(loan.loan_id);
    setRenewed(loan.loan_id);
    try {
      const renewed = await renewMyLibraryLoan(orgSlug, loan.loan_id);
      report.said(`Renewed: ${title}. Now due ${dueText(renewed.due_on, renewed.due_time)}.`);
      void queryClient.invalidateQueries({ queryKey: myLoansKey(orgSlug) });
      // Renewing a late loan charges its fine.
      void queryClient.invalidateQueries({ queryKey: myChargesKey(orgSlug) });
    } catch (err) {
      report.failed(`Not renewed: ${title}. ${err instanceof Error ? err.message : ''}`.trim());
    } finally {
      setRenewing(null);
    }
  };

  return (
    <section aria-labelledby="patron-loans" className="mb-8">
      <h2 id="patron-loans" className={sectionHeading}>On loan</h2>
      {loans.length === 0 ? (
        <p className="text-archive">Nothing on loan.</p>
      ) : (
        <ul ref={listRef} className="divide-y divide-lichen">
          {loans.map((loan) => (
            <li key={loan.loan_id} data-loan={loan.loan_id} tabIndex={-1} className="py-3 flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <Title orgSlug={orgSlug} title={loan.title} recordId={loan.bib_record_id} copy={loan.copy} />
                <p className={`text-sm ${loan.overdue ? 'text-semantic-error font-medium' : 'text-archive'}`}>
                  {[
                    `${loan.overdue ? 'Overdue: was due' : 'Due'} ${dueText(loan.due_on, loan.due_time)}`,
                    loan.renewals > 0 && `renewed ${loan.renewals} time${loan.renewals === 1 ? '' : 's'}`,
                  ].filter(Boolean).join(' · ')}
                </p>
                {loan.overdue && loan.lost_on && <p className="text-sm text-archive">{lostOnForPatron(loan.lost_on)}</p>}
                {loan.renew_problem && <p className="text-sm text-archive">{loan.renew_problem}</p>}
              </div>
              {loan.can_renew && (
                <button
                  type="button"
                  onClick={() => void renew(loan)}
                  aria-label={`Renew: ${loan.title ?? 'this item'}`}
                  aria-disabled={renewing === loan.loan_id || undefined}
                  className={`btn btn-secondary min-h-[44px] ${focusRing}`}
                >
                  {renewing === loan.loan_id ? 'Renewing…' : 'Renew'}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {loans.length > 0 && !features.renewals && (
        <p className="text-sm text-archive mt-2">To renew a loan, ask at the library.</p>
      )}
      {loans.length > 0 && features.renewals && cannotRenew && (
        <p className="text-sm text-archive mt-2">
          {explained ? 'Renewing is not possible until that is resolved.' : cannotRenew}
        </p>
      )}
    </section>
  );
}

function holdLine(hold: MyLibraryHold): string {
  const label = hold.status === 'ready' && hold.pickup_by ? `${hold.status_label} by ${formatDayShort(hold.pickup_by)}`
    : hold.suspended && hold.suspended_until ? `${hold.status_label} until ${formatDayShort(hold.suspended_until)}`
      : hold.status_label;
  return [
    label,
    hold.queue_position != null && `number ${hold.queue_position} in the queue`,
    hold.status === 'waiting' && hold.expires_on && `not needed after ${formatDayShort(hold.expires_on)}`,
    hold.status !== 'ready' && hold.status !== 'waiting' && hold.closed_at && formatDayShort(hold.closed_at.slice(0, 10)),
  ].filter(Boolean).join(' · ');
}

function HoldRow({ orgSlug, hold, confirming, onAsk, onCancel, onKeep }: {
  orgSlug: string;
  hold: MyLibraryHold;
  confirming: boolean;
  onAsk?: () => void;
  onCancel?: () => void;
  onKeep?: () => void;
}) {
  const title = hold.title ?? 'this title';
  const askRef = useRef<HTMLButtonElement>(null);
  const keepRef = useRef<HTMLButtonElement>(null);
  useFocusWhenLost(confirming, () => (confirming ? keepRef.current : askRef.current));
  return (
    <li className="py-3 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <Title orgSlug={orgSlug} title={hold.title} recordId={hold.bib_record_id} copy={hold.copy} />
        <p className={`text-sm ${hold.status === 'ready' ? 'text-forest font-medium' : 'text-archive'}`}>{holdLine(hold)}</p>
      </div>
      {onAsk && hold.can_cancel && !confirming && (
        <button ref={askRef} type="button" onClick={onAsk} aria-label={`Cancel hold: ${title}`} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
          Cancel
        </button>
      )}
      {confirming && (
        <div role="group" aria-label={`Cancel your hold on ${title}?`} className="w-full sm:w-auto space-y-2">
          <p className="text-sm text-ink">
            {hold.status === 'ready'
              ? 'Cancel this hold? The copy put aside for you goes to the next person waiting.'
              : 'Cancel this hold? You lose your place in the queue.'}
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={onCancel} className={`btn btn-primary min-h-[44px] ${focusRing}`}>Cancel the hold</button>
            <button ref={keepRef} type="button" onClick={onKeep} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Keep it</button>
          </div>
        </div>
      )}
    </li>
  );
}

function Holds({ orgSlug, features, report }: { orgSlug: string; features: LibraryPatronFeatures; report: Report }) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const { data, isLoading, error } = useQuery({
    queryKey: myHoldsKey(orgSlug),
    queryFn: () => getMyLibraryHolds(orgSlug),
    retry: false,
  });
  // A hold cancelled here takes its row away. One placed or ready since the
  // page was last open changes the list too, and moves no one.
  const cancelled = useRef(false);
  useFocusWhenLost(data, () => (cancelled.current ? headingRef.current : null));
  if (isLoading) return <div className="flex justify-center py-6"><MadronaLoader label="Loading your holds…" /></div>;
  if (error || !data) {
    return <p role="alert" className="text-semantic-error mb-8">Your holds could not be loaded. Try again in a moment.</p>;
  }
  if (!features.holds && data.open.length === 0 && data.closed.length === 0) return null;

  const cancel = async (hold: MyLibraryHold) => {
    setConfirming(null);
    cancelled.current = true;
    try {
      await cancelMyLibraryHold(orgSlug, hold.hold_id);
      report.said(`Hold cancelled: ${hold.title ?? 'the title'}.`);
      void queryClient.invalidateQueries({ queryKey: myHoldsKey(orgSlug) });
    } catch (err) {
      report.failed(err instanceof Error ? err.message : 'The hold could not be cancelled.');
    }
  };

  return (
    <section aria-labelledby="patron-holds" className="mb-8">
      <h2 id="patron-holds" ref={headingRef} tabIndex={-1} className={sectionHeading}>Holds</h2>
      {data.open.length === 0 ? (
        <p className="text-archive">
          {features.holds ? (
            <>No holds. Find a title in the <Link to={`/c/${orgSlug}/library`} className={PATRON_LINK_CLASS}>library catalog</Link> and place a hold.</>
          ) : 'No holds.'}
        </p>
      ) : (
        <ul className="divide-y divide-lichen">
          {data.open.map((hold) => (
            <HoldRow
              key={hold.hold_id}
              orgSlug={orgSlug}
              hold={hold}
              confirming={confirming === hold.hold_id}
              onAsk={() => setConfirming(hold.hold_id)}
              onCancel={() => void cancel(hold)}
              onKeep={() => setConfirming(null)}
            />
          ))}
        </ul>
      )}
      {data.open.some((h) => h.status === 'ready') && (
        <p className="text-sm text-archive mt-2">
          Collect a copy that is ready at the desk. It is kept for you for {data.pickup_days} day{data.pickup_days === 1 ? '' : 's'} the library is open.
        </p>
      )}
      {data.closed.length > 0 && (
        <section aria-labelledby="patron-holds-closed" className="mt-4">
          <h3 id="patron-holds-closed" className="text-base font-semibold text-ink mb-1">Closed in the last 30 days</h3>
          <ul className="divide-y divide-lichen">
            {data.closed.map((hold) => <HoldRow key={hold.hold_id} orgSlug={orgSlug} hold={hold} confirming={false} />)}
          </ul>
        </section>
      )}
    </section>
  );
}

function Requests({ orgSlug, features, note, report }: {
  orgSlug: string; features: LibraryPatronFeatures; note: string | null; report: Report;
}) {
  const { data, isLoading, error } = useQuery({
    queryKey: myRequestsKey(orgSlug),
    queryFn: () => getMyLibraryRequests(orgSlug),
    retry: false,
  });
  if (isLoading) return <div className="flex justify-center py-6"><MadronaLoader label="Loading your requests…" /></div>;
  if (error || !data) {
    return <p role="alert" className="text-semantic-error">Your requests could not be loaded. Try again in a moment.</p>;
  }
  if (!features.requests && data.open.length === 0 && data.closed.length === 0) return null;
  return <MyRequests orgSlug={orgSlug} data={data} note={features.requests ? note : null} canRequest={features.requests} report={report} />;
}

/** What they owe, and what the library owes them back: shown only when
 * there is something. */
function Charges({ orgSlug }: { orgSlug: string }) {
  const { data, error } = useQuery({
    queryKey: myChargesKey(orgSlug),
    queryFn: () => getMyLibraryCharges(orgSlug),
    retry: false,
  });
  if (error) {
    return <p role="alert" className="text-semantic-error mb-8">What you owe could not be loaded. Try again in a moment.</p>;
  }
  const owedBack = Number(data?.refund_due ?? 0) > 0;
  if (!data || (data.charges.length === 0 && !owedBack)) return null;
  return (
    <section aria-labelledby="patron-charges" className="mb-8">
      <h2 id="patron-charges" className={sectionHeading}>{data.charges.length > 0 ? 'What you owe' : 'Money owed back to you'}</h2>
      {owedBack && (
        <p className="text-ink mb-2">
          The library owes you <strong>{formatMoney(data.refund_due, data.currency)}</strong> back, for an item charged
          as lost that came back. Please ask at the library.
        </p>
      )}
      {data.charges.length > 0 && (
        <p className="text-ink mb-2">
          You owe the library <strong>{formatMoney(data.balance, data.currency)}</strong>. Please pay at the library.
        </p>
      )}
      <ul className="divide-y divide-lichen">
        {data.charges.map((c) => (
          <li key={c.charge_id} className="py-3 flex flex-wrap justify-between gap-2">
            <span>
              <span className="text-ink">{c.description ? `${c.label}: ${c.description}` : c.label}</span>
              {(c.title || c.copy) && (
                <span className="block text-sm text-archive">{[c.title, c.copy].filter(Boolean).join(', ')}</span>
              )}
              <span className="block text-sm text-archive">Charged {formatDayShort(c.charged_on)}</span>
            </span>
            <span className="text-ink">
              {formatMoney(c.outstanding, data.currency)}
              {c.outstanding !== c.amount && (
                <span className="block text-sm text-archive">of {formatMoney(c.amount, data.currency)}</span>
              )}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

const pinInputClass =
  'min-h-[44px] w-full px-3 py-2 rounded border border-archive bg-parchment-warm text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

/** Their PIN, for signing in with their card number: choose one, or change it. */
function MyPin({ orgSlug, hasPin, signedInWith, report }: {
  orgSlug: string;
  hasPin: boolean;
  signedInWith: LibraryPatronSignedInWith | null;
  report: Report;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState('');
  const [pin, setPin] = useState('');
  const [again, setAgain] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  // Signed in with a link, the link proved who they are: no current PIN needed.
  const needsCurrent = hasPin && signedInWith === 'pin';
  const buttonRef = useRef<HTMLButtonElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  useFocusWhenLost(open, () => (open ? firstField(formRef.current) : buttonRef.current));

  const close = () => {
    setOpen(false);
    setCurrent('');
    setPin('');
    setAgain('');
    setError('');
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    const problem = (needsCurrent && !current ? 'Enter your current PIN.' : null)
      ?? pinProblem(pin) ?? (pin !== again ? 'The two new PINs are not the same.' : null);
    if (problem) {
      setError(problem);
      return;
    }
    setError('');
    setSaving(true);
    try {
      await chooseMyLibraryPatronPin(orgSlug, pin, needsCurrent ? current : null);
      void queryClient.invalidateQueries({ queryKey: patronSessionKey(orgSlug) });
      void queryClient.invalidateQueries({ queryKey: myLoansKey(orgSlug) });
      report.said('Your PIN is saved. Use it with your card number to sign in.');
      close();
    } catch (err) {
      setCurrent('');
      setError(err instanceof ApiError && (err.status === 400 || err.status === 422)
        ? err.message : 'Your PIN could not be saved. Try again in a moment.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <section aria-labelledby="patron-pin" className="mb-8">
      <h2 id="patron-pin" className={sectionHeading}>Your PIN</h2>
      <p className="text-ink mb-3">
        {hasPin
          ? 'You can sign in with your card number and PIN.'
          : 'Choose a PIN to sign in with your card number next time.'}
      </p>
      {!open ? (
        <button ref={buttonRef} type="button" onClick={() => setOpen(true)} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
          {hasPin ? 'Change your PIN' : 'Choose a PIN'}
        </button>
      ) : (
        <form ref={formRef} onSubmit={(e) => void submit(e)} noValidate aria-label={hasPin ? 'Change your PIN' : 'Choose a PIN'}
          className="max-w-md flex flex-col gap-4">
          <p className="text-sm text-archive">4 to 32 letters, digits or punctuation, with no spaces.</p>
          {needsCurrent && (
            <div className="flex flex-col gap-1">
              <label htmlFor={`${id}-current`} className="text-sm font-medium text-ink">Current PIN</label>
              <input id={`${id}-current`} type="password" autoComplete="current-password" value={current}
                onChange={(e) => setCurrent(e.target.value)} className={pinInputClass}
                aria-describedby={error ? `${id}-error` : undefined} />
            </div>
          )}
          <div className="flex flex-col gap-1">
            <label htmlFor={`${id}-new`} className="text-sm font-medium text-ink">New PIN</label>
            <input id={`${id}-new`} type="password" autoComplete="new-password" value={pin}
              onChange={(e) => setPin(e.target.value)} className={pinInputClass}
              aria-describedby={error ? `${id}-error` : undefined} />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor={`${id}-again`} className="text-sm font-medium text-ink">New PIN again</label>
            <input id={`${id}-again`} type="password" autoComplete="new-password" value={again}
              onChange={(e) => setAgain(e.target.value)} className={pinInputClass}
              aria-describedby={error ? `${id}-error` : undefined} />
          </div>
          {error && <p id={`${id}-error`} role="alert" className="text-sm text-semantic-error">{error}</p>}
          <div className="flex flex-wrap gap-3">
            <button type="submit" aria-disabled={saving || undefined} className="btn-primary min-h-[44px]">
              {saving ? 'Saving…' : 'Save PIN'}
            </button>
            <button type="button" onClick={close} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
          </div>
        </form>
      )}
    </section>
  );
}

/** Their account at the library's sign-in service: link it to sign in
 * with it, or unlink it. */
function MySignInService({ orgSlug, service, report }: { orgSlug: string; service: LibrarySignInService; report: Report }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const [busy, setBusy] = useState(false);
  const problem = serviceErrorText(params.get('service_error'), service.label);
  const linkRef = useRef<HTMLAnchorElement>(null);
  useFocusWhenLost(service.linked, () => linkRef.current);
  const unlink = async () => {
    if (busy) return;
    setBusy(true);
    try {
      await unlinkMySignInService(orgSlug);
      await queryClient.invalidateQueries({ queryKey: patronSessionKey(orgSlug) });
      report.said(`Unlinked: your ${service.label} account no longer signs you in.`);
    } catch {
      report.failed(`Your ${service.label} account could not be unlinked. Try again in a moment.`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section aria-labelledby={`${id}-title`} className="mt-10">
      <h2 id={`${id}-title`} className="text-xl font-semibold text-forest mb-2">Signing in with {service.label}</h2>
      {params.get('linked') === '1' && service.linked && (
        <p className="mb-3 text-semantic-success">Linked: next time you can sign in with {service.label}.</p>
      )}
      {problem && <p role="alert" className="mb-3 text-semantic-error">{problem}</p>}
      {service.linked ? (
        <>
          <p className="text-ink mb-3">Your {service.label} account is linked to your library card, so you can sign in with it.</p>
          <button type="button" onClick={() => void unlink()} aria-disabled={busy || undefined}
            className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
            Unlink my {service.label} account
          </button>
        </>
      ) : (
        <>
          <p className="text-ink mb-3">Link your {service.label} account to sign in with it next time.</p>
          <a ref={linkRef} href={signInServiceUrl(orgSlug, true)} className={`btn btn-secondary inline-flex items-center min-h-[44px] ${focusRing}`}>
            Link my {service.label} account
          </a>
        </>
      )}
    </section>
  );
}

function Account({ orgSlug, features, note, signedInWith, signInService }: {
  orgSlug: string;
  features: LibraryPatronFeatures;
  note: string | null;
  signedInWith: LibraryPatronSignedInWith | null;
  signInService: LibrarySignInService | null;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [said, setSaid] = useState('');
  const [failure, setFailure] = useState('');
  const { data, isLoading, error } = useQuery({
    queryKey: myLoansKey(orgSlug),
    queryFn: () => getMyLibraryLoans(orgSlug),
    retry: false,
  });

  if (isLoading) return <div className="flex justify-center py-16"><MadronaLoader label="Loading your account…" /></div>;
  if (error instanceof ApiError && error.status === 401) {
    return (
      <>
        <h1 className="font-serif text-3xl font-light text-ink mb-4">My account</h1>
        <p className="text-ink mb-4">Sign in to see what you have on loan, your holds and your requests.</p>
        <Link to={patronPath(orgSlug, 'sign-in')} className={PATRON_LINK_CLASS}>Sign in</Link>
      </>
    );
  }
  if (error || !data) {
    return <p role="alert" className="text-semantic-error">Your account could not be loaded. Try again in a moment.</p>;
  }

  const report: Report = {
    said: (text) => { setFailure(''); setSaid(text); },
    failed: (text) => { setSaid(''); setFailure(text); },
  };
  const signOut = async () => {
    let logoutUrl: string | null = null;
    try {
      logoutUrl = await libraryPatronSignOut(orgSlug);
    } finally {
      for (const key of [myLoansKey(orgSlug), myHoldsKey(orgSlug), myRequestsKey(orgSlug), myChargesKey(orgSlug)]) {
        queryClient.removeQueries({ queryKey: key });
      }
      void queryClient.invalidateQueries({ queryKey: patronSessionKey(orgSlug) });
      // Signed in with the library's sign-in service: out of it too.
      if (logoutUrl) window.location.assign(logoutUrl);
      else navigate(`/c/${orgSlug}/library`);
    }
  };
  const { patron } = data;
  const doings = patronDoings(features);
  const stopped = doings ? cannotRequest(patron, doings) : null;

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
        <div>
          <h1 className="font-serif text-3xl font-light text-ink">My account</h1>
          <p className="text-archive mt-1">
            {patron.display_name}{patron.card_number ? ` · Card ${patron.card_number}` : ''}
            {patron.registration_current && patron.registration_ends
              ? ` · Registered until ${formatDayShort(patron.registration_ends)}` : ''}
          </p>
        </div>
        <button type="button" onClick={() => void signOut()} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
          Sign out
        </button>
      </div>
      {stopped && <p className="mb-4 p-3 rounded border border-semantic-error/30 bg-semantic-error/10 text-semantic-error">{stopped}</p>}
      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && <p role="alert" className="mb-4 text-sm text-semantic-error">{failure}</p>}
      <Loans
        orgSlug={orgSlug}
        features={features}
        loans={data.loans}
        cannotRenew={data.cannot_renew}
        explained={!!stopped}
        report={report}
      />
      <Holds orgSlug={orgSlug} features={features} report={report} />
      <Requests orgSlug={orgSlug} features={features} note={note} report={report} />
      <Charges orgSlug={orgSlug} />
      {features.pins && <MyPin orgSlug={orgSlug} hasPin={patron.has_pin} signedInWith={signedInWith} report={report} />}
      {signInService && <MySignInService orgSlug={orgSlug} service={signInService} report={report} />}
    </>
  );
}

export default function LibraryPatronAccountPage() {
  const { orgSlug = '' } = useParams<{ orgSlug: string }>();
  return (
    <PatronPageLayout orgSlug={orgSlug} title="My account">
      {(session) => (
        <Account
          orgSlug={orgSlug}
          features={session.features}
          note={session.note}
          signedInWith={session.signedInWith}
          signInService={session.signInService}
        />
      )}
    </PatronPageLayout>
  );
}
