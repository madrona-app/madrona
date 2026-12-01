/**
 * Reading-room requests: the steps a request can take next, in desk words,
 * and how to name the copy it is for. Kept out of the .tsx files so those
 * export components only.
 */
import type { LibraryRequest, LibraryRequestItem, LibraryRequestStatus, LibraryRequestStep } from '../../lib/api/library';

export interface StepChoice {
  step: LibraryRequestStep;
  label: string;
  /** Said once it is done: "<done> <copy>". */
  done: string;
}

const DELIVER: StepChoice = { step: 'deliver', label: 'At the desk', done: 'At the desk:' };
const ISSUE: StepChoice = { step: 'issue', label: 'Hand out', done: 'Handed out:' };
const RETURN: StepChoice = { step: 'return', label: 'Take back', done: 'Taken back to the desk:' };
const COMPLETE: StepChoice = { step: 'complete', label: 'Back to the shelf', done: 'Back to the shelf:' };

/** What can happen next, in the order a desk does it. Cancelling is apart. */
export const NEXT_STEPS: Record<LibraryRequestStatus, StepChoice[]> = {
  pending: [DELIVER, ISSUE],
  on_hold: [ISSUE, COMPLETE],
  in_use: [RETURN, COMPLETE],
  completed: [],
  cancelled: [],
};

/** A request can be cancelled while the copy is not with the researcher. */
export const canCancel = (status: LibraryRequestStatus) => status === 'pending' || status === 'on_hold';

export const isOpen = (status: LibraryRequestStatus) => status === 'pending' || status === 'on_hold' || status === 'in_use';

/** "Herbal, v.2 1901" — the title with the volume and date that tell copies apart. */
export function copyLabel(item: LibraryRequestItem | null): string {
  if (!item) return 'A deleted copy';
  return [item.title, item.enumeration, item.chronology].filter(Boolean).join(', ');
}

/** "Back to the shelf: Herbal, for Okafor, Ada." */
export function stepAnnouncement(choice: StepChoice, request: LibraryRequest): string {
  const who = request.patron ? `, for ${request.patron.display_name}` : '';
  return `${choice.done} ${copyLabel(request.item)}${who}.`;
}
