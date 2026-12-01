/**
 * RequestActions — the next steps for one reading-room request, as buttons:
 * at the desk, hand out, take back, back to the shelf, and cancel (with a
 * reason, and whether the copy was not on the shelf, which marks it missing).
 *
 * The parent shows what happened: ``onDone`` gets the request as it now is
 * and a sentence to announce, ``onError`` the refusal.
 */
import { useId, useState, type FormEvent } from 'react';
import {
  cancelLibraryRequest,
  stepLibraryRequest,
  type LibraryRequest,
} from '../../lib/api/library';
import { useAccessibleModal, getModalAriaProps } from '../../hooks/useAccessibleModal';
import { ModalPortal } from '../ModalPortal';
import { NEXT_STEPS, canCancel, copyLabel, stepAnnouncement, type StepChoice } from './libraryRequests';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

interface Props {
  orgId: string;
  request: LibraryRequest;
  onDone: (request: LibraryRequest, announcement: string) => void;
  onError: (message: string) => void;
}

function CancelDialog({ request, onClose, onCancel }: {
  request: LibraryRequest;
  onClose: () => void;
  onCancel: (reason: string, notOnShelf: boolean) => void;
}) {
  const uid = useId();
  const [reason, setReason] = useState('');
  const [notOnShelf, setNotOnShelf] = useState(false);
  const { modalRef, titleId, descriptionId } = useAccessibleModal({ isOpen: true, onClose, titlePrefix: 'cancel-request' });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onCancel(reason.trim(), notOnShelf);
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
          <form onSubmit={submit}>
            <div className="px-6 py-5 border-b border-lichen">
              <h2 id={titleId} className="m-0 text-lg font-semibold text-ink">Cancel this request?</h2>
              <p id={descriptionId} className="text-sm text-archive mt-1">
                {copyLabel(request.item)}{request.patron ? `, for ${request.patron.display_name}` : ''}. The copy goes back
                to being available.
              </p>
            </div>
            <div className="px-6 py-5 space-y-4">
              <div>
                <label htmlFor={`${uid}-reason`} className="block text-sm font-medium text-ink mb-1">Reason (optional)</label>
                <input
                  id={`${uid}-reason`}
                  value={reason}
                  maxLength={500}
                  onChange={(e) => setReason(e.target.value)}
                  className={fieldClass}
                />
              </div>
              {request.status === 'pending' && (
                <div className="flex items-start gap-2">
                  <input
                    id={`${uid}-missing`}
                    type="checkbox"
                    checked={notOnShelf}
                    onChange={(e) => setNotOnShelf(e.target.checked)}
                    className="mt-1"
                  />
                  <label htmlFor={`${uid}-missing`} className="text-sm text-ink">
                    It was not on the shelf: mark the copy missing
                  </label>
                </div>
              )}
            </div>
            <div className="px-6 py-4 border-t border-lichen flex justify-end gap-3">
              <button type="button" onClick={onClose} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
                Keep the request
              </button>
              <button type="submit" className={`btn btn-primary min-h-[44px] ${focusRing}`}>
                Cancel request
              </button>
            </div>
          </form>
        </div>
      </div>
    </ModalPortal>
  );
}

export default function RequestActions({ orgId, request, onDone, onError }: Props) {
  const [busy, setBusy] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const steps = NEXT_STEPS[request.status];
  if (steps.length === 0 && !canCancel(request.status)) return null;

  const run = async (choice: StepChoice) => {
    setBusy(true);
    try {
      const next = await stepLibraryRequest(orgId, request.request_id, choice.step);
      onDone(next, stepAnnouncement(choice, next));
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const cancel = async (reason: string, notOnShelf: boolean) => {
    setCancelling(false);
    setBusy(true);
    try {
      const next = await cancelLibraryRequest(orgId, request.request_id, { reason: reason || null, not_on_shelf: notOnShelf });
      const missing = notOnShelf ? ' The copy is marked missing.' : '';
      onDone(next, `Cancelled: ${copyLabel(next.item)}.${missing}`);
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const copy = copyLabel(request.item);
  return (
    <div className="flex flex-wrap gap-2">
      {steps.map((choice, i) => (
        <button
          key={choice.step}
          type="button"
          disabled={busy}
          onClick={() => void run(choice)}
          aria-label={`${choice.label}: ${copy}`}
          className={`btn ${i === 0 ? 'btn-secondary' : 'btn-tertiary'} min-h-[44px] ${focusRing}`}
        >
          {choice.label}
        </button>
      ))}
      {canCancel(request.status) && (
        <button
          type="button"
          disabled={busy}
          onClick={() => setCancelling(true)}
          aria-label={`Cancel request: ${copy}`}
          className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}
        >
          Cancel
        </button>
      )}
      {cancelling && <CancelDialog request={request} onClose={() => setCancelling(false)} onCancel={(r, n) => void cancel(r, n)} />}
    </div>
  );
}
