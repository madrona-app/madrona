/**
 * The labels form (pages/library/LibraryLabelsPage.tsx): its fields, a hand-
 * measured sheet's measurements, and the request it makes.
 */
import type {
  LibraryLabelKind, LibraryLabelLayoutFields, LibraryLabelsRequest, LibraryLabelSymbology,
} from '../../lib/api/library';

export const MEASURES: { key: keyof LibraryLabelLayoutFields; label: string }[] = [
  { key: 'columns', label: 'Columns' },
  { key: 'rows', label: 'Rows' },
  { key: 'width', label: 'Label width (mm)' },
  { key: 'height', label: 'Label height (mm)' },
  { key: 'top', label: 'Top margin (mm)' },
  { key: 'left', label: 'Left margin (mm)' },
  { key: 'pitch_x', label: 'Label to label across (mm)' },
  { key: 'pitch_y', label: 'Label to label down (mm)' },
];

export interface LabelForm {
  kind: LibraryLabelKind;
  which: 'barcodes' | 'added';
  barcodes: string;
  start: string;
  end: string;
  location: string;
  layout: string;
  custom: Record<string, string>;
  startAt: string;
  perCopy: string;
  symbology: LibraryLabelSymbology;
  includeCopy: boolean;
  includeCode: boolean;
  outline: boolean;
}

/** The request, or what is wrong with the form. */
export function labelsRequest(form: LabelForm, perSheet: number | undefined): LibraryLabelsRequest | string {
  const startAt = Number(form.startAt);
  const perCopy = Number(form.perCopy);
  if (!Number.isInteger(startAt) || startAt < 1 || (perSheet !== undefined && startAt > perSheet)) {
    return `Start at a label from 1 to ${perSheet ?? 'the labels on a sheet'}.`;
  }
  if (!Number.isInteger(perCopy) || perCopy < 1 || perCopy > 10) return 'Print 1 to 10 labels a copy.';
  const out: LibraryLabelsRequest = {
    kind: form.kind, layout: form.layout, start_at: startAt, per_copy: perCopy, symbology: form.symbology,
    include_copy: form.includeCopy, include_location_code: form.includeCode, outline: form.outline,
  };
  if (form.layout === 'custom') {
    const custom: Record<string, number | string> = { page: form.custom.page || 'letter' };
    for (const { key, label } of MEASURES) {
      const n = Number(form.custom[key]);
      if (form.custom[key] === undefined || form.custom[key].trim() === '' || !Number.isFinite(n) || n < 0) {
        return `Enter the sheet's ${label.replace(/ \(mm\)$/, '').toLowerCase()}.`;
      }
      custom[key] = n;
    }
    out.custom = custom as unknown as LibraryLabelLayoutFields;
  }
  if (form.which === 'barcodes') {
    const barcodes = form.barcodes.split(/[\r\n,;\t]+/).map((b) => b.trim()).filter(Boolean);
    if (!barcodes.length) return 'Scan or enter at least one barcode.';
    out.barcodes = barcodes;
  } else {
    if (!form.start || !form.end || form.start > form.end) return 'Choose a first day on or before the last day.';
    out.added = { start: form.start, end: form.end, location_id: form.location || null };
  }
  return out;
}
