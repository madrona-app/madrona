/**
 * HoldTitle — on a public catalog record, the way a signed-in patron places a
 * hold: on the title (the next copy of it that comes back, or one pulled from
 * the shelf), or, with ``itemId``, on one copy only, such as a volume of a
 * set. A short form takes the last day they want it, if any. The server
 * checks everything again (routers/discover_library_patron.py) and its
 * refusal is shown as it says it. Focus follows the form: to its field when
 * it opens, back to the button when cancelled, to what happened once placed.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { placeMyLibraryHold, type MyLibraryHold } from '../../../lib/api/discoverLibraryPatron';
import { today } from '../../../lib/libraryDates';
import { firstField, useFocusWhenLost } from '../../../lib/focusWhenLost';
import { myHoldsKey } from './useLibraryPatronSession';
import { PATRON_LINK_CLASS, patronPath } from './patronText';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

function placed(hold: MyLibraryHold): string {
  if (hold.queue_position === 1) return 'Hold placed. You are first in the queue.';
  if (hold.queue_position) return `Hold placed. You are number ${hold.queue_position} in the queue.`;
  return 'Hold placed.';
}

export default function HoldTitle({ orgSlug, recordId, itemId, copy, hint }: {
  orgSlug: string;
  recordId: string;
  /** One copy only; without it, the title. */
  itemId?: string;
  /** Names the copy held ("v.2"); without it, the title is meant. */
  copy?: string;
  /** Said under the form: what a hold on the title does here. */
  hint?: string;
}) {
  const uid = useId();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [lastDay, setLastDay] = useState('');
  const [error, setError] = useState('');
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState<MyLibraryHold | null>(null);
  const what = copy ? `Place a hold on ${copy}` : 'Place a hold';
  const buttonRef = useRef<HTMLButtonElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const doneRef = useRef<HTMLParagraphElement>(null);
  const stage = done ? 'done' : open ? 'form' : 'button';
  useFocusWhenLost(stage, () => (
    stage === 'form' ? firstField(formRef.current) : stage === 'done' ? doneRef.current : buttonRef.current
  ));

  if (done) {
    return (
      <p ref={doneRef} tabIndex={-1} role="status" className="mt-1 basis-full text-sm text-ink">
        {placed(done)}{' '}
        <Link to={patronPath(orgSlug, 'account')} className={PATRON_LINK_CLASS}>See my holds</Link>
      </p>
    );
  }
  if (!open) {
    return (
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen(true)}
        aria-label={what}
        className={`btn btn-secondary ${copy ? 'mt-1' : ''} min-h-[44px] ${focusRing}`}
      >
        {copy ? 'Hold' : 'Place a hold'}
      </button>
    );
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (sending) return;
    if (lastDay && lastDay < today()) {
      setError('Choose today or a later day.');
      return;
    }
    setError('');
    setSending(true);
    try {
      setDone(await placeMyLibraryHold(orgSlug, { bib_record_id: recordId, item_id: itemId ?? null, expires_on: lastDay || null }));
      void queryClient.invalidateQueries({ queryKey: myHoldsKey(orgSlug) });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The hold could not be placed.');
    } finally {
      setSending(false);
    }
  };

  return (
    <form ref={formRef} onSubmit={(e) => void submit(e)} noValidate aria-label={what} className="mt-2 basis-full space-y-3 max-w-sm">
      {hint && <p className="text-sm text-archive">{hint}</p>}
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <div>
        <label htmlFor={`${uid}-last`} className="block text-sm font-medium text-ink mb-1">Not needed after (optional)</label>
        <input
          id={`${uid}-last`}
          type="date"
          min={today()}
          value={lastDay}
          onChange={(e) => setLastDay(e.target.value)}
          aria-describedby={`${uid}-last-hint`}
          className={fieldClass}
        />
        <p id={`${uid}-last-hint`} className="text-xs text-archive mt-1">If no copy is ready for you by then, the hold ends.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="submit" className={`btn btn-primary min-h-[44px] ${focusRing}`} aria-disabled={sending || undefined}>
          {sending ? 'Placing…' : 'Place hold'}
        </button>
        <button type="button" onClick={() => setOpen(false)} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
      </div>
    </form>
  );
}
