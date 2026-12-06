/**
 * RequestCopy — on a public catalog record, the way to request one copy for
 * the reading room: a link to sign in, or, signed in, a short form (the day
 * they will come, a note for the desk). A day the library is closed is
 * refused here first. The server checks everything again
 * (routers/discover_library_patron.py). Focus follows the form: to its first
 * field when it opens, back to the button when cancelled, to what happened
 * once it is sent.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { NO_CLOSED_DAYS, placeMyLibraryRequest, type LibraryClosedDays } from '../../../lib/api/discoverLibraryPatron';
import { today } from '../../../lib/libraryDates';
import { firstField, useFocusWhenLost } from '../../../lib/focusWhenLost';
import { myRequestsKey } from './useLibraryPatronSession';
import { closedDaysText, closedOnMessage, PATRON_LINK_CLASS, patronPath, rememberReturn } from './patronText';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

export default function RequestCopy({ orgSlug, itemId, requestable, copy, signedIn, closed = NO_CLOSED_DAYS, onRequested }: {
  orgSlug: string;
  itemId: string;
  /** On the shelf now. Once this patron has requested it, it no longer is,
   * but the confirmation stays. */
  requestable: boolean;
  /** "v.2", or "this copy": names the copy in labels. */
  copy: string;
  signedIn: boolean;
  /** When the library is closed (the patron session says). */
  closed?: LibraryClosedDays;
  /** Called once the copy is requested, to refresh what the page shows. */
  onRequested: () => void;
}) {
  const uid = useId();
  const queryClient = useQueryClient();
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const [neededOn, setNeededOn] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const doneRef = useRef<HTMLParagraphElement>(null);
  const stage = done ? 'done' : open ? 'form' : 'button';
  useFocusWhenLost(stage, () => (
    stage === 'form' ? firstField(formRef.current) : stage === 'done' ? doneRef.current : buttonRef.current
  ));

  if (!done && !requestable) return null;
  if (!signedIn) {
    return (
      <Link
        to={patronPath(orgSlug, 'sign-in')}
        onClick={() => rememberReturn(orgSlug, location.pathname)}
        aria-label={`Sign in to request ${copy}`}
        className={`block mt-1 text-sm ${PATRON_LINK_CLASS}`}
      >
        Sign in to request
      </Link>
    );
  }
  if (done) {
    return (
      <p ref={doneRef} tabIndex={-1} role="status" className="mt-1 basis-full text-sm text-ink">
        Requested.{' '}
        <Link to={patronPath(orgSlug, 'account')} className={PATRON_LINK_CLASS}>See my requests</Link>
      </p>
    );
  }
  if (!open) {
    return (
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen(true)}
        aria-label={`Request ${copy}`}
        className={`btn btn-secondary mt-1 min-h-[44px] ${focusRing}`}
      >
        Request
      </button>
    );
  }

  const closedText = closedDaysText(closed);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (sending) return;
    if (neededOn && neededOn < today()) {
      setError('Choose today or a later day.');
      return;
    }
    const shut = neededOn ? closedOnMessage(closed, neededOn) : null;
    if (shut) {
      setError(shut);
      return;
    }
    setError('');
    setSending(true);
    try {
      await placeMyLibraryRequest(orgSlug, { item_id: itemId, needed_on: neededOn || null, notes: notes.trim() || null });
      setDone(true);
      void queryClient.invalidateQueries({ queryKey: myRequestsKey(orgSlug) });
      onRequested();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The request could not be sent.');
    } finally {
      setSending(false);
    }
  };

  return (
    <form ref={formRef} onSubmit={(e) => void submit(e)} noValidate aria-label={`Request ${copy}`} className="mt-2 basis-full space-y-3 max-w-sm">
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <div>
        <label htmlFor={`${uid}-day`} className="block text-sm font-medium text-ink mb-1">The day you will come (optional)</label>
        <input
          id={`${uid}-day`}
          type="date"
          min={today()}
          value={neededOn}
          onChange={(e) => setNeededOn(e.target.value)}
          aria-describedby={closedText ? `${uid}-day-hint` : undefined}
          className={fieldClass}
        />
        {closedText && <p id={`${uid}-day-hint`} className="text-xs text-archive mt-1">{closedText}</p>}
      </div>
      <div>
        <label htmlFor={`${uid}-notes`} className="block text-sm font-medium text-ink mb-1">A note for the desk (optional)</label>
        <input
          id={`${uid}-notes`}
          value={notes}
          maxLength={1000}
          onChange={(e) => setNotes(e.target.value)}
          aria-describedby={`${uid}-notes-hint`}
          className={fieldClass}
        />
        <p id={`${uid}-notes-hint`} className="text-xs text-archive mt-1">For example, which box or volume you need.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="submit" className={`btn btn-primary min-h-[44px] ${focusRing}`} aria-disabled={sending || undefined}>
          {sending ? 'Sending…' : 'Send request'}
        </button>
        <button type="button" onClick={() => setOpen(false)} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
      </div>
    </form>
  );
}
