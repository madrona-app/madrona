/**
 * The batch edit form (pages/library/LibraryBatchEditPage.tsx): its fields
 * and the request they make. A field left "as it is" isn't sent; "none"
 * sends null, which clears it.
 */
import type { CopyNoteType, LibraryBatchChanges, LibraryBatchSelect } from '../../lib/api/library';

export const KEEP = '';
export const CLEAR = '__none__';

export type FlagChoice = '' | 'set' | 'clear';
export const BATCH_FLAGS = [
  { key: 'withdrawn', label: 'Withdrawn', setLabel: 'Mark withdrawn', clearLabel: 'Back in the collection' },
  { key: 'damaged', label: 'Damaged', setLabel: 'Mark damaged', clearLabel: 'Not damaged' },
  { key: 'not_for_loan', label: 'Not for loan', setLabel: 'Mark not for loan', clearLabel: 'For loan' },
  { key: 'restricted', label: 'Restricted', setLabel: 'Mark restricted', clearLabel: 'Not restricted' },
] as const;
export type BatchFlagKey = (typeof BATCH_FLAGS)[number]['key'];

export const BATCH_VALUES = [
  { key: 'location_id', label: 'Location', clearLabel: 'As its holding' },
  { key: 'temporary_location_id', label: 'Temporary location', clearLabel: 'None' },
  { key: 'material_type_id', label: 'Material type', clearLabel: 'None' },
  { key: 'loan_type_id', label: 'Loan type', clearLabel: 'None' },
  { key: 'temporary_loan_type_id', label: 'Temporary loan type', clearLabel: 'None' },
] as const;
export type BatchValueKey = (typeof BATCH_VALUES)[number]['key'];

export interface BatchForm {
  which: 'barcodes' | 'filter';
  barcodes: string;
  location: string;
  from: string;
  to: string;
  materialType: string;
  status: string;
  values: Record<BatchValueKey, string>;
  newStatus: string;
  flags: Record<BatchFlagKey, FlagChoice>;
  reasons: Record<BatchFlagKey, string>;
  addNote: boolean;
  noteType: CopyNoteType;
  noteText: string;
  notePrivate: boolean;
}

export function emptyBatchForm(): BatchForm {
  return {
    which: 'barcodes', barcodes: '', location: '', from: '', to: '', materialType: '', status: '',
    values: { location_id: KEEP, temporary_location_id: KEEP, material_type_id: KEEP, loan_type_id: KEEP, temporary_loan_type_id: KEEP },
    newStatus: KEEP,
    flags: { withdrawn: '', damaged: '', not_for_loan: '', restricted: '' },
    reasons: { withdrawn: '', damaged: '', not_for_loan: '', restricted: '' },
    addNote: false, noteType: 'action', noteText: '', notePrivate: true,
  };
}

/** The request, or what is wrong with the form. */
export function batchRequest(form: BatchForm): { select: LibraryBatchSelect; changes: LibraryBatchChanges } | string {
  const select: LibraryBatchSelect = {};
  if (form.which === 'barcodes') {
    const barcodes = form.barcodes.split(/[\r\n,;\t]+/).map((b) => b.trim()).filter(Boolean);
    if (!barcodes.length) return 'Scan or enter at least one barcode.';
    select.barcodes = barcodes;
  } else {
    if (!form.location && !form.materialType && !form.status) {
      return 'Choose a location, a material type or a status.';
    }
    if (form.location) select.location_id = form.location;
    if (form.from.trim()) select.call_number_from = form.from.trim();
    if (form.to.trim()) select.call_number_to = form.to.trim();
    if (form.materialType) select.material_type_id = form.materialType;
    if (form.status) select.status = form.status;
  }
  const changes: LibraryBatchChanges = {};
  for (const { key } of BATCH_VALUES) {
    const v = form.values[key];
    if (v === CLEAR) changes[key] = null;
    else if (v) changes[key] = v;
  }
  if (form.newStatus) changes.status = form.newStatus;
  for (const { key } of BATCH_FLAGS) {
    if (form.flags[key] === 'set') changes[key] = { set: true, reason: form.reasons[key].trim() || null };
    else if (form.flags[key] === 'clear') changes[key] = { set: false };
  }
  if (form.addNote) {
    if (!form.noteText.trim()) return 'Write the note to add.';
    changes.note = { note_type: form.noteType, text: form.noteText.trim(), is_private: form.notePrivate };
  }
  if (!Object.keys(changes).length) return 'Choose what to change.';
  return { select, changes };
}
