/**
 * HoldActions — what the desk can do with an open hold: suspend a waiting
 * one until a day (it keeps its place), resume it, or cancel it with a
 * reason. Cancelling a hold whose copy is on the hold shelf says where the
 * copy goes now: to the next hold, or back to the shelf.
 */
import { useId, useState, type FormEvent, type ReactNode } from 'react';
import {
  cancelLibraryHold,
  updateLibraryHold,
  type LibraryHold,
  type LibraryHoldShelving,
} from '../../lib/api/library';
import { useAccessibleModal, getModalAriaProps } from '../../hooks/useAccessibleModal';
import { ModalPortal } from '../ModalPortal';
import { addDays, today } from '../../lib/libraryDates';
import { formatDayShort } from '@/lib/formatters';
import { holdPatron, holdTarget } from './holdText';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

interface Props {
  orgId: string;
  hold: LibraryHold;
  /** ``announcement`` says what was done; ``copyNow`` where a copy let go of went. */
  onDone: (announcement: string, copyNow?: LibraryHoldShelving | null) => void;
  onError: (message: string) => void;
}

function Dialog({ title, description, children, onClose, onSubmit, submitLabel, keepLabel }: {
  title: string;
  description: string;
  children: ReactNode;
  onClose: () => void;
  onSubmit: () => void;
  submitLabel: string;
  keepLabel: string;
}) {
  const { modalRef, titleId, descriptionId } = useAccessibleModal({ isOpen: true, onClose, titlePrefix: 'library-hold' });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onSubmit();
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
              <h2 id={titleId} className="m-0 text-lg font-semibold text-ink">{title}</h2>
              <p id={descriptionId} className="text-sm text-archive mt-1">{description}</p>
            </div>
            <div className="px-6 py-5 space-y-4">{children}</div>
            <div className="px-6 py-4 border-t border-lichen flex justify-end gap-3">
              <button type="button" onClick={onClose} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>{keepLabel}</button>
              <button type="submit" className={`btn btn-primary min-h-[44px] ${focusRing}`}>{submitLabel}</button>
            </div>
          </form>
        </div>
      </div>
    </ModalPortal>
  );
}

export default function HoldActions({ orgId, hold, onDone, onError }: Props) {
  const uid = useId();
  const [dialog, setDialog] = useState<'cancel' | 'suspend' | null>(null);
  const [reason, setReason] = useState('');
  const [until, setUntil] = useState(() => addDays(today(), 7));
  const [busy, setBusy] = useState(false);
  const what = holdTarget(hold);
  const whose = `${what}, for ${holdPatron(hold)}`;

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    try {
      await work();
      setDialog(null);
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const cancel = () => run(async () => {
    const out = await cancelLibraryHold(orgId, hold.hold_id, reason.trim() || null);
    onDone(`Hold cancelled: ${whose}.`, out.copy_now);
  });
  const suspend = () => run(async () => {
    if (!until) throw new Error('Choose the day the hold starts again.');
    await updateLibraryHold(orgId, hold.hold_id, { suspended_until: until });
    onDone(`Hold suspended until ${formatDayShort(until)}: ${whose}.`);
  });
  const resume = () => run(async () => {
    await updateLibraryHold(orgId, hold.hold_id, { suspended_until: null });
    onDone(`Hold resumed: ${whose}.`);
  });

  return (
    <div className="flex flex-wrap gap-2">
      {hold.status === 'waiting' && (hold.suspended_until ? (
        <button type="button" disabled={busy} onClick={() => void resume()} aria-label={`Resume the hold: ${whose}`} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
          Resume
        </button>
      ) : (
        <button type="button" disabled={busy} onClick={() => setDialog('suspend')} aria-label={`Suspend the hold: ${whose}`} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
          Suspend
        </button>
      ))}
      <button type="button" disabled={busy} onClick={() => setDialog('cancel')} aria-label={`Cancel the hold: ${whose}`} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
        Cancel
      </button>
      {dialog === 'cancel' && (
        <Dialog
          title="Cancel this hold?"
          description={`${whose}.${hold.status === 'ready' ? ' The copy on the hold shelf goes to the next hold, or back to the shelf.' : ''}`}
          onClose={() => setDialog(null)}
          onSubmit={() => void cancel()}
          submitLabel={busy ? 'Cancelling…' : 'Cancel hold'}
          keepLabel="Keep the hold"
        >
          <div>
            <label htmlFor={`${uid}-reason`} className="block text-sm font-medium text-ink mb-1">Reason (optional)</label>
            <input id={`${uid}-reason`} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} className={fieldClass} />
          </div>
        </Dialog>
      )}
      {dialog === 'suspend' && (
        <Dialog
          title="Suspend this hold?"
          description={`${whose}. It keeps its place in the queue, and is passed over until the day you choose.`}
          onClose={() => setDialog(null)}
          onSubmit={() => void suspend()}
          submitLabel={busy ? 'Suspending…' : 'Suspend'}
          keepLabel="Keep it as it is"
        >
          <div>
            <label htmlFor={`${uid}-until`} className="block text-sm font-medium text-ink mb-1">Starts again on</label>
            <input id={`${uid}-until`} type="date" value={until} min={addDays(today(), 1)} onChange={(e) => setUntil(e.target.value)} className={fieldClass} />
          </div>
        </Dialog>
      )}
    </div>
  );
}
