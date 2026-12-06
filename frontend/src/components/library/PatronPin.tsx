/**
 * PatronPin — a patron's PIN, on their page: whether they have one, whether
 * too many wrong ones have locked it, and, for staff who change patrons
 * (library.patrons.edit), setting the PIN the patron chooses at the desk,
 * removing it, and unlocking it. Staff never see a PIN.
 * Backend: routers/library_patrons.py, services/library_patron_pins.py.
 * The form takes focus from its button, and gives it back.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import {
  removeLibraryPatronPin,
  setLibraryPatronPin,
  unlockLibraryPatronPin,
  unlinkLibraryPatronSignInService,
  type LibraryPatron,
} from '../../lib/api/library';
import { formatDateShort, formatTime } from '@/lib/formatters';
import { pinProblem } from './pinText';
import { firstField, useFocusWhenLost } from '../../lib/focusWhenLost';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

export default function PatronPin({ orgId, patron, canEdit, onChanged }: {
  orgId: string;
  patron: LibraryPatron;
  canEdit: boolean;
  /** The patron as saved after a change. */
  onChanged: (patron: LibraryPatron) => void;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [pin, setPin] = useState('');
  const [again, setAgain] = useState('');
  const [error, setError] = useState('');
  const [failure, setFailure] = useState('');
  const [said, setSaid] = useState('');
  const [busy, setBusy] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  useFocusWhenLost(open, () => (open ? firstField(formRef.current) : buttonRef.current));

  const act = async (step: () => Promise<LibraryPatron>, done: string) => {
    if (busy) return false;
    setBusy(true);
    setFailure('');
    try {
      onChanged(await step());
      setSaid(done);
      return true;
    } catch (err) {
      setSaid('');
      setFailure((err as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const close = () => {
    setOpen(false);
    setPin('');
    setAgain('');
    setError('');
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const problem = pinProblem(pin) ?? (pin !== again ? 'The two PINs are not the same.' : null);
    if (problem) {
      setError(problem);
      return;
    }
    setError('');
    if (await act(() => setLibraryPatronPin(orgId, patron.patron_id, pin), patron.pin_set ? 'PIN changed.' : 'PIN set.')) close();
  };

  const locked = patron.pin_locked_until;
  return (
    <div className="space-y-3">
      <p className="text-ink">
        {patron.pin_set && patron.pin_set_at ? `Has a PIN, set ${formatDateShort(patron.pin_set_at)}.` : 'No PIN.'}
      </p>
      {locked && (
        <p className="p-3 rounded-lg bg-semantic-warning/10 border border-semantic-warning/30 text-sm text-ink">
          Locked after too many wrong PINs, until {formatTime(locked)}.
        </p>
      )}
      <p className="text-sm text-archive">
        With their card number, a PIN signs the patron in to the online catalog, where the library allows it, and lets
        them borrow at self-check machines that ask for one. The patron chooses it; staff never see it. Setting or
        removing one signs them out of the online catalog.
      </p>
      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && <p role="alert" className="text-sm text-semantic-error">{failure}</p>}
      {canEdit && !open && (
        <div className="flex flex-wrap gap-3">
          <button ref={buttonRef} type="button" onClick={() => setOpen(true)} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
            {patron.pin_set ? 'Change PIN' : 'Set a PIN'}
          </button>
          {locked && (
            <button
              type="button"
              onClick={() => void act(() => unlockLibraryPatronPin(orgId, patron.patron_id), 'PIN unlocked.')}
              aria-disabled={busy || undefined}
              className={`btn btn-secondary min-h-[44px] ${focusRing}`}
            >
              Unlock PIN
            </button>
          )}
          {patron.pin_set && (
            <button
              type="button"
              onClick={() => void act(() => removeLibraryPatronPin(orgId, patron.patron_id), 'PIN removed.')}
              aria-disabled={busy || undefined}
              className={`btn btn-tertiary min-h-[44px] ${focusRing}`}
            >
              Remove PIN
            </button>
          )}
        </div>
      )}
      {patron.sign_in_service && (
        <div className="border-t border-lichen pt-3 space-y-2">
          <p className="text-ink">
            Has linked their account at the library&rsquo;s sign-in service
            {patron.sign_in_service.linked_at ? `, on ${formatDateShort(patron.sign_in_service.linked_at)}` : ''}, and can
            sign in to the online catalog with it.
            {patron.sign_in_service.last_used_at ? ` Last used ${formatDateShort(patron.sign_in_service.last_used_at)}.` : ''}
          </p>
          {canEdit && (
            <button
              type="button"
              onClick={() => void act(() => unlinkLibraryPatronSignInService(orgId, patron.patron_id),
                'Unlinked from the sign-in service, and signed out of the online catalog.')}
              aria-disabled={busy || undefined}
              className={`btn btn-tertiary min-h-[44px] ${focusRing}`}
            >
              Unlink the sign-in service
            </button>
          )}
        </div>
      )}
      {canEdit && open && (
        <form ref={formRef} onSubmit={(e) => void submit(e)} noValidate aria-label={patron.pin_set ? 'Change PIN' : 'Set a PIN'}
          className="border border-lichen rounded-lg p-4 space-y-4">
          {error && (
            <p id={`${id}-error`} role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
              {error}
            </p>
          )}
          <p className="text-sm text-archive">Let the patron type it: 4 to 32 letters, digits or punctuation, no spaces.</p>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor={`${id}-pin`} className="block text-sm font-medium text-ink mb-1">New PIN</label>
              <input id={`${id}-pin`} type="password" autoComplete="new-password" value={pin}
                onChange={(e) => setPin(e.target.value)} aria-invalid={error ? true : undefined}
                aria-describedby={error ? `${id}-error` : undefined} className={fieldClass} />
            </div>
            <div>
              <label htmlFor={`${id}-again`} className="block text-sm font-medium text-ink mb-1">The PIN again</label>
              <input id={`${id}-again`} type="password" autoComplete="new-password" value={again}
                onChange={(e) => setAgain(e.target.value)} aria-invalid={error ? true : undefined}
                aria-describedby={error ? `${id}-error` : undefined} className={fieldClass} />
            </div>
          </div>
          <div className="flex flex-wrap gap-3">
            <button type="submit" aria-disabled={busy || undefined} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
              {busy ? 'Saving…' : 'Save PIN'}
            </button>
            <button type="button" onClick={close} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
          </div>
        </form>
      )}
    </div>
  );
}
