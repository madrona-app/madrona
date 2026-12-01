/**
 * LibraryVisitsPage — the reading-room sign-in register.
 *
 * Route: /organizations/:orgId/library/visits
 *
 * Patrons sign in at the desk as they arrive (by scanning their card) and out
 * as they leave. The page shows who is in the reading room now, with a way to
 * sign each out, now or at the time they left, and to sign everyone out at
 * closing; and the register for any day. A patron signs in only while their
 * registration is current and no block stops them.
 *
 * These visits are what the reading-room statistics count as user days and
 * user hours. Seeing the register takes library.circulation.view; signing in
 * and out library.circulation.edit.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, DoorOpen } from 'lucide-react';
import {
  deleteLibraryVisit,
  getLibraryVisits,
  signInLibraryVisit,
  signOutAllLibraryVisits,
  signOutLibraryVisit,
  type LibraryVisit,
} from '../../lib/api/library';
import { formatDayShort, formatNumber, formatTime } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { useAccessibleModal, getModalAriaProps } from '../../hooks/useAccessibleModal';
import { ModalPortal } from '../../components/ModalPortal';
import ConfirmDialog from '../../components/ConfirmDialog';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { today } from '../../lib/libraryDates';
import { formatDuration, hasNotHappened, localDay, localMoment, minutesBetween } from '../../components/library/visitTimes';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const th = 'px-4 py-3 text-left text-sm font-medium text-ink';
const td = 'px-4 py-3 text-ink';
// A day's register, or everyone in now, is never more than this.
const SHOWN = 500;

const who = (v: LibraryVisit) => v.patron?.display_name ?? 'A deleted patron';

function SignIn({ orgId, onSignedIn }: { orgId: string; onSignedIn: (visit: LibraryVisit) => void }) {
  const uid = useId();
  const [card, setCard] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const cardRef = useRef<HTMLInputElement>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!card.trim()) {
      setError('Enter the patron’s card number.');
      cardRef.current?.focus();
      return;
    }
    setSaving(true);
    try {
      const visit = await signInLibraryVisit(orgId, { card_number: card.trim() });
      setCard('');
      onSignedIn(visit);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
      cardRef.current?.focus();
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate aria-labelledby={`${uid}-title`} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6">
      <h2 id={`${uid}-title`} className="text-lg font-medium text-ink mb-3">Sign a patron in</h2>
      {error && (
        <p role="alert" className="mb-3 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-end gap-3">
        <div className="grow max-w-sm">
          <label htmlFor={`${uid}-card`} className="block text-sm font-medium text-ink mb-1">Card number</label>
          <input id={`${uid}-card`} ref={cardRef} value={card} onChange={(e) => setCard(e.target.value)} className={fieldClass} autoComplete="off" />
        </div>
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Signing in…' : 'Sign in'}
        </button>
      </div>
    </form>
  );
}

function LeftEarlierDialog({ visit, onClose, onSignOut }: {
  visit: LibraryVisit;
  onClose: () => void;
  onSignOut: (at: string) => void;
}) {
  const uid = useId();
  const day = localDay(visit.signed_in_at);
  const [time, setTime] = useState('');
  const [error, setError] = useState('');
  const { modalRef, titleId, descriptionId } = useAccessibleModal({ isOpen: true, onClose, titlePrefix: 'left-earlier' });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!time) {
      setError('Enter the time they left.');
      return;
    }
    const at = localMoment(day, time);
    if (new Date(at).getTime() < new Date(visit.signed_in_at).getTime()) {
      setError(`They signed in at ${formatTime(visit.signed_in_at)}; choose a later time.`);
      return;
    }
    if (hasNotHappened(at)) {
      setError('Choose a time that has passed.');
      return;
    }
    onSignOut(at);
  };

  return (
    <ModalPortal>
      {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- backdrop click-to-dismiss; Escape closes via useAccessibleModal */}
      <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-ink/50" data-modal-layer="1000" onClick={onClose}>
        {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions */}
        <div
          ref={modalRef}
          {...getModalAriaProps(titleId, descriptionId)}
          className="bg-parchment rounded-lg max-w-[500px] w-[90%] shadow-xl"
          onClick={(e) => e.stopPropagation()}
        >
          <form onSubmit={submit} noValidate>
            <div className="px-6 py-5 border-b border-lichen">
              <h2 id={titleId} className="m-0 text-lg font-semibold text-ink">When did {who(visit)} leave?</h2>
              <p id={descriptionId} className="text-sm text-archive mt-1">
                They signed in on {formatDayShort(day)} at {formatTime(visit.signed_in_at)}. Their time counts until
                then.
              </p>
            </div>
            <div className="px-6 py-5">
              {error && <p role="alert" className="mb-3 text-sm text-semantic-error">{error}</p>}
              <label htmlFor={`${uid}-time`} className="block text-sm font-medium text-ink mb-1">Left at</label>
              <input id={`${uid}-time`} type="time" value={time} onChange={(e) => setTime(e.target.value)} className={fieldClass} />
            </div>
            <div className="px-6 py-4 border-t border-lichen flex justify-end gap-3">
              <button type="button" onClick={onClose} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
              <button type="submit" className={`btn btn-primary min-h-[44px] ${focusRing}`}>Sign out</button>
            </div>
          </form>
        </div>
      </div>
    </ModalPortal>
  );
}

function PatronName({ visit, base, linked }: { visit: LibraryVisit; base: string; linked: boolean }) {
  if (!visit.patron) return <span className="text-archive">A deleted patron</span>;
  return (
    <>
      {linked ? (
        <Link to={`${base}/patrons/${visit.patron.patron_id}`} className={`text-bark hover:text-copper-dark font-medium rounded ${focusRing}`}>
          {visit.patron.display_name}
        </Link>
      ) : <span className="font-medium">{visit.patron.display_name}</span>}
      {visit.patron.card_number && <div className="text-sm text-archive">Card {visit.patron.card_number}</div>}
    </>
  );
}

export default function LibraryVisitsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const canAct = hasPermission('library.circulation.edit');
  const canSeePatrons = hasPermission('library.patrons.view');
  const [day, setDay] = useState(today);
  const [said, setSaid] = useState('');
  const [failure, setFailure] = useState('');
  const [leaving, setLeaving] = useState<LibraryVisit | null>(null);
  const [removing, setRemoving] = useState<LibraryVisit | null>(null);
  const [closing, setClosing] = useState(false);

  const inNow = useQuery({
    queryKey: ['library-visits', orgId, 'in'],
    queryFn: () => getLibraryVisits(orgId!, { signed_in: true, limit: SHOWN }),
    enabled: !!orgId,
  });
  const register = useQuery({
    queryKey: ['library-visits', orgId, 'day', day],
    queryFn: () => getLibraryVisits(orgId!, { day, limit: SHOWN }),
    enabled: !!orgId && !!day,
  });

  if (!orgId) return null;
  const base = `/organizations/${orgId}/library`;
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['library-visits', orgId] });
  const act = async (work: () => Promise<string>) => {
    setFailure('');
    try {
      setSaid(await work());
      void refresh();
    } catch (err) {
      setFailure((err as Error).message);
    }
  };

  const signOut = (visit: LibraryVisit, at?: string) => {
    setLeaving(null);
    void act(async () => {
      await signOutLibraryVisit(orgId, visit.visit_id, at ?? null);
      return `Signed out: ${who(visit)}.`;
    });
  };
  const signOutAll = () => {
    setClosing(false);
    void act(async () => {
      const { signed_out: n } = await signOutAllLibraryVisits(orgId);
      return `Signed out ${formatNumber(n)} ${n === 1 ? 'patron' : 'patrons'}.`;
    });
  };
  const remove = (visit: LibraryVisit) => {
    setRemoving(null);
    void act(async () => {
      await deleteLibraryVisit(orgId, visit.visit_id);
      return `Deleted the sign-in for ${who(visit)}.`;
    });
  };

  const present = inNow.data?.items ?? [];
  const count = inNow.data?.signed_in_now ?? 0;
  const dayVisits = register.data?.items ?? [];

  return (
    <div className="max-w-6xl mx-auto">
      <Link to={`${base}/requests`} className={`inline-flex items-center gap-1 text-sm text-bark hover:text-copper-dark mb-3 rounded ${focusRing}`}>
        <ArrowLeft size={16} aria-hidden="true" />
        Reading room
      </Link>
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex items-center gap-4 min-w-0 mb-3">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true">
            <DoorOpen size={28} className="text-bark" />
          </div>
          <div>
            <h1 className="text-2xl font-semibold text-ink">Sign-in register</h1>
            <p className="text-sm text-archive mt-0.5">
              {inNow.data ? `${formatNumber(count)} in the reading room now` : 'Loading…'}
            </p>
          </div>
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Patrons sign in as they arrive and out as they leave; going out for lunch and back is a second visit. The
          reading-room statistics count each patron once a day as a user day, and their time in the room as user hours.
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 mb-4 text-semantic-error">
          {failure}
        </p>
      )}

      {canAct && <SignIn orgId={orgId} onSignedIn={(v) => { setFailure(''); setSaid(`Signed in: ${who(v)}.`); void refresh(); }} />}

      <section aria-labelledby={`${uid}-in`} className="mb-8">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
          <h2 id={`${uid}-in`} className="text-lg font-medium text-ink">In the reading room now</h2>
          {canAct && count > 0 && (
            <button type="button" onClick={() => setClosing(true)} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
              Sign everyone out
            </button>
          )}
        </div>
        {inNow.isLoading ? (
          <div className="flex items-center justify-center min-h-[10vh]"><MadronaLoader label="Loading…" /></div>
        ) : inNow.error ? (
          <p role="alert" className="text-semantic-error">Could not load the register: {(inNow.error as Error).message}</p>
        ) : present.length === 0 ? (
          <p className="text-sm text-archive">No one is signed in.</p>
        ) : (
          <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
            <table className="w-full">
              <caption className="sr-only">Patrons signed in now</caption>
              <thead className="bg-stone/50">
                <tr>
                  <th scope="col" className={th}>Patron</th>
                  <th scope="col" className={th}>Signed in</th>
                  {canAct && <th scope="col" className={th}><span className="sr-only">Actions</span></th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-lichen">
                {present.map((v) => (
                  <tr key={v.visit_id} className="align-top">
                    <th scope="row" className="px-4 py-3 text-left font-normal">
                      <PatronName visit={v} base={base} linked={canSeePatrons} />
                    </th>
                    <td className={td}>
                      {v.left_open ? `${formatDayShort(localDay(v.signed_in_at))}, ${formatTime(v.signed_in_at)}` : formatTime(v.signed_in_at)}
                      {v.left_open && (
                        <span className="block text-sm text-semantic-error">Not signed out that day: give the time they left</span>
                      )}
                    </td>
                    {canAct && (
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-2">
                          {!v.left_open && (
                            <button type="button" onClick={() => signOut(v)} aria-label={`Sign out ${who(v)}`} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
                              Sign out
                            </button>
                          )}
                          <button type="button" onClick={() => setLeaving(v)} aria-label={`Left earlier: ${who(v)}`} className={`btn ${v.left_open ? 'btn-secondary' : 'btn-tertiary'} min-h-[44px] ${focusRing}`}>
                            Left earlier…
                          </button>
                          <button type="button" onClick={() => setRemoving(v)} aria-label={`Delete the sign-in for ${who(v)}`} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>
                            Delete
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby={`${uid}-day`}>
        <div className="flex flex-wrap items-end justify-between gap-3 mb-3">
          <h2 id={`${uid}-day`} className="text-lg font-medium text-ink">The register for {day ? formatDayShort(day) : 'a day'}</h2>
          <div>
            <label htmlFor={`${uid}-date`} className="block text-sm font-medium text-ink mb-1">Day</label>
            <input id={`${uid}-date`} type="date" value={day} max={today()} onChange={(e) => setDay(e.target.value)} className={fieldClass} />
          </div>
        </div>
        {register.isLoading ? (
          <div className="flex items-center justify-center min-h-[10vh]"><MadronaLoader label="Loading…" /></div>
        ) : register.error ? (
          <p role="alert" className="text-semantic-error">Could not load the register: {(register.error as Error).message}</p>
        ) : dayVisits.length === 0 ? (
          <p className="text-sm text-archive">No one signed in that day.</p>
        ) : (
          <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
            <table className="w-full">
              <caption className="sr-only">Sign-ins on {formatDayShort(day)}, latest first</caption>
              <thead className="bg-stone/50">
                <tr>
                  <th scope="col" className={th}>Patron</th>
                  <th scope="col" className={th}>In</th>
                  <th scope="col" className={th}>Out</th>
                  <th scope="col" className={th}>Time</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-lichen">
                {dayVisits.map((v) => (
                  <tr key={v.visit_id} className="align-top">
                    <th scope="row" className="px-4 py-3 text-left font-normal">
                      <PatronName visit={v} base={base} linked={canSeePatrons} />
                    </th>
                    <td className={td}>{formatTime(v.signed_in_at)}</td>
                    <td className={td}>
                      {v.signed_out_at
                        ? (localDay(v.signed_out_at) === localDay(v.signed_in_at)
                          ? formatTime(v.signed_out_at)
                          : `${formatDayShort(localDay(v.signed_out_at))}, ${formatTime(v.signed_out_at)}`)
                        : <span className="text-archive">Still signed in</span>}
                    </td>
                    <td className={td}>
                      {v.signed_out_at ? formatDuration(minutesBetween(v.signed_in_at, v.signed_out_at)) : <span className="text-archive">None yet</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {leaving && <LeftEarlierDialog visit={leaving} onClose={() => setLeaving(null)} onSignOut={(at) => signOut(leaving, at)} />}
      <ConfirmDialog
        isOpen={removing !== null}
        onClose={() => setRemoving(null)}
        onConfirm={() => { if (removing) remove(removing); }}
        title="Delete this sign-in?"
        message="Only for a sign-in made by mistake, such as the wrong card. It is not counted in the statistics."
        confirmText="Delete sign-in"
        confirmStyle="danger"
      />
      <ConfirmDialog
        isOpen={closing}
        onClose={() => setClosing(false)}
        onConfirm={signOutAll}
        title="Sign everyone out?"
        message={`The ${formatNumber(count)} ${count === 1 ? 'patron' : 'patrons'} still signed in are signed out now. Someone left over from an earlier day counts only until the end of that day.`}
        confirmText="Sign everyone out"
        confirmStyle="primary"
      />
    </div>
  );
}
