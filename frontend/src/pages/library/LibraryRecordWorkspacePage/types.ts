/**
 * The library record workspace's fields and sections: the bibliographic
 * description, the headings on it, and the library's copies.
 */
import { BookOpen, History, Library, Tags } from 'lucide-react';
import type { SectionGroup } from '../../../components/record-detail';
import type { BibRecord, BibRecordFields, BibRecordInput, RecordType } from '../../../lib/api/library';

export type SaveStatus = 'idle' | 'saving' | 'saved' | 'error';

/** Text fields of the description, as the form holds them. */
export type TextKey = Exclude<keyof BibRecordFields, 'record_type' | 'date_earliest' | 'date_latest' | 'suppressed'>;
export type FormData = Record<TextKey | 'date_earliest' | 'date_latest', string> & {
  record_type: RecordType;
  suppressed: boolean;
};
/** Fields that can be wrong, in the order they appear. */
export type CheckedKey = 'record_type' | 'title' | 'date_earliest' | 'date_latest';
export const CHECKED_KEYS: CheckedKey[] = ['record_type', 'title', 'date_earliest', 'date_latest'];

export const TEXT_KEYS: TextKey[] = [
  'title', 'subtitle', 'statement_of_responsibility', 'edition', 'place', 'publisher',
  'date_display', 'extent', 'series_statement', 'language', 'isbn', 'issn', 'lccn',
  'oclc_number', 'call_number', 'format_notes', 'notes',
];

export function emptyForm(): FormData {
  const f = { record_type: 'book' as RecordType, date_earliest: '', date_latest: '', suppressed: false } as FormData;
  for (const k of TEXT_KEYS) f[k] = '';
  return f;
}

export function fromRecord(r: BibRecord): FormData {
  const f = emptyForm();
  f.record_type = (r.record_type ?? 'book') as RecordType;
  for (const k of TEXT_KEYS) f[k] = (r[k] as string | null | undefined) ?? '';
  f.date_earliest = r.date_earliest != null ? String(r.date_earliest) : '';
  f.date_latest = r.date_latest != null ? String(r.date_latest) : '';
  f.suppressed = !!r.suppressed;
  return f;
}

/** What is sent: never a field this user cannot see, which would blank it. */
export function toInput(f: FormData, hidden: Set<string>): BibRecordInput {
  const out: Record<string, unknown> = { record_type: f.record_type };
  for (const k of TEXT_KEYS) out[k] = f[k].trim() ? f[k].trim() : null;
  out.date_earliest = f.date_earliest.trim() ? Number(f.date_earliest) : null;
  out.date_latest = f.date_latest.trim() ? Number(f.date_latest) : null;
  out.suppressed = f.suppressed;
  for (const k of hidden) delete out[k];
  return out as BibRecordInput;
}

const YEAR = /^-?\d{1,4}$/;

export function validate(f: FormData, hidden: Set<string>): Partial<Record<CheckedKey, string>> {
  const errors: Partial<Record<CheckedKey, string>> = {};
  // The workspace select offers an empty choice; a record always has a type.
  if (!hidden.has('record_type') && !f.record_type) errors.record_type = 'Choose a record type.';
  if (!hidden.has('title') && !f.title.trim()) errors.title = 'Enter a title.';
  const early = f.date_earliest.trim();
  const late = f.date_latest.trim();
  if (early && !YEAR.test(early)) errors.date_earliest = 'Enter the earliest year as a number, for example 1957.';
  if (late && !YEAR.test(late)) errors.date_latest = 'Enter the latest year as a number, for example 1968.';
  if (early && late && !errors.date_earliest && !errors.date_latest && Number(late) < Number(early)) {
    errors.date_latest = 'The latest year must be the same as or later than the earliest year.';
  }
  return errors;
}

export const SECTION_GROUP_DEFS: SectionGroup[] = [
  {
    id: 'description',
    label: 'Description',
    icon: BookOpen,
    defaultExpanded: true,
    sections: [
      { id: 'title', label: 'Title and responsibility', dataKey: 'title' },
      { id: 'publication', label: 'Publication', dataKey: 'publication' },
      { id: 'physical', label: 'Description', dataKey: 'physical' },
      { id: 'identifiers', label: 'Identifiers and classification', dataKey: 'identifiers' },
      { id: 'notes', label: 'Notes', dataKey: 'notes' },
      { id: 'catalog', label: 'Public catalog', dataKey: 'catalog' },
    ],
  },
  {
    id: 'headings',
    label: 'Headings',
    icon: Tags,
    defaultExpanded: false,
    sections: [
      { id: 'names', label: 'Names', dataKey: 'names' },
      { id: 'subjects', label: 'Subjects', dataKey: 'subjects' },
    ],
  },
  {
    id: 'copies',
    label: 'Copies',
    icon: Library,
    defaultExpanded: false,
    sections: [
      { id: 'holdings', label: 'Holdings and items', dataKey: 'holdings' },
      { id: 'holds', label: 'Holds', dataKey: 'holds' },
      { id: 'copy_notes', label: 'About the library’s copies', dataKey: 'copy_notes' },
      { id: 'media', label: 'Covers and pages', dataKey: 'media' },
    ],
  },
  {
    id: 'admin',
    label: 'Admin',
    icon: History,
    defaultExpanded: false,
    sections: [{ id: 'history', label: 'Change history', dataKey: 'history' }],
  },
];

export const SECTION_GROUPS: Record<string, string> = Object.fromEntries(
  SECTION_GROUP_DEFS.flatMap((g) => g.sections.map((s) => [s.id, g.id])),
);
export const GROUP_ORDER = SECTION_GROUP_DEFS.map((g) => g.id);
export const ALL_SECTION_IDS = SECTION_GROUP_DEFS.flatMap((g) => g.sections.map((s) => s.id));

/** Open at first: the title, and the copies a desk most often looks for. */
export const INITIAL_EXPANDED_SECTIONS: Record<string, boolean> = Object.fromEntries(
  ALL_SECTION_IDS.map((id) => [id, id === 'title' || id === 'publication' || id === 'holdings']),
);
