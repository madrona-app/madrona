/**
 * The patron workspace's fields and sections: what they have and want from
 * the library, then who they are and their registration.
 */
import { ArrowLeftRight, History, IdCard } from 'lucide-react';
import type { SectionGroup } from '../../../components/record-detail';
import type { LibraryPatron, LibraryPatronInput } from '../../../lib/api/library';
import { today } from '../../../lib/libraryDates';

export type SaveStatus = 'idle' | 'saving' | 'saved' | 'error';

export const FIELDS = [
  'family_name', 'given_names', 'card_number', 'email', 'phone', 'address', 'affiliation', 'research_topic',
  'category_id', 'registered_on', 'expires_on', 'identity_checked_on', 'rules_accepted_on', 'notes',
] as const;
export type Field = (typeof FIELDS)[number];
export type FormData = Record<Field, string>;

/** Fields that can be wrong here, before the server says so. */
export type CheckedKey = 'family_name' | 'expires_on';
export const CHECKED_KEYS: CheckedKey[] = ['family_name', 'expires_on'];

export function toForm(p: LibraryPatron | null): FormData {
  const form = Object.fromEntries(FIELDS.map((f) => [f, ''])) as FormData;
  if (!p) return { ...form, registered_on: today() };
  for (const f of FIELDS) form[f] = (p[f] as string | null) ?? '';
  return form;
}

const orNull = (s: string) => (s.trim() ? s.trim() : null);

export function toInput(f: FormData): LibraryPatronInput {
  return Object.fromEntries(FIELDS.map((k) => [k, orNull(f[k])])) as LibraryPatronInput;
}

export function validate(f: FormData): Partial<Record<CheckedKey, string>> {
  const errors: Partial<Record<CheckedKey, string>> = {};
  if (!f.family_name.trim()) errors.family_name = 'Enter a family name.';
  if (f.expires_on && f.registered_on && f.expires_on < f.registered_on) {
    errors.expires_on = 'The registration cannot end before it starts.';
  }
  return errors;
}

export const SECTION_GROUP_DEFS: SectionGroup[] = [
  {
    id: 'circulation',
    label: 'Circulation',
    icon: ArrowLeftRight,
    defaultExpanded: true,
    sections: [
      { id: 'loans', label: 'On loan', dataKey: 'loans' },
      { id: 'holds', label: 'Holds', dataKey: 'holds' },
      { id: 'charges', label: 'Fines and charges', dataKey: 'charges' },
      { id: 'blocks', label: 'Blocks', dataKey: 'blocks' },
      { id: 'requests', label: 'Reading-room requests', dataKey: 'requests' },
      { id: 'notices', label: 'Notices', dataKey: 'notices' },
    ],
  },
  {
    id: 'patron',
    label: 'Patron',
    icon: IdCard,
    defaultExpanded: true,
    sections: [
      { id: 'identity', label: 'Who they are', dataKey: 'identity' },
      { id: 'contact', label: 'How to reach them', dataKey: 'contact' },
      { id: 'research', label: 'Their research', dataKey: 'research' },
      { id: 'registration', label: 'Registration', dataKey: 'registration' },
      { id: 'pin', label: 'PIN', dataKey: 'pin' },
      { id: 'notes', label: 'Staff notes', dataKey: 'notes' },
    ],
  },
  {
    id: 'admin',
    label: 'Admin',
    icon: History,
    defaultExpanded: false,
    sections: [
      { id: 'sharing', label: 'Sharing their data', dataKey: 'sharing' },
      { id: 'reads', label: 'Who saw their details', dataKey: 'reads' },
      { id: 'history', label: 'Change history', dataKey: 'history' },
    ],
  },
];

export const SECTION_GROUPS: Record<string, string> = Object.fromEntries(
  SECTION_GROUP_DEFS.flatMap((g) => g.sections.map((s) => [s.id, g.id])),
);
export const GROUP_ORDER = SECTION_GROUP_DEFS.map((g) => g.id);
export const ALL_SECTION_IDS = SECTION_GROUP_DEFS.flatMap((g) => g.sections.map((s) => s.id));

/** Open at first: what they have and what is kept for them. */
export const INITIAL_EXPANDED_SECTIONS: Record<string, boolean> = Object.fromEntries(
  ALL_SECTION_IDS.map((id) => [id, id === 'loans' || id === 'holds']),
);
/** Open at first, for staff who don't see that: who they are and their registration. */
export const REGISTRATION_EXPANDED_SECTIONS: Record<string, boolean> = Object.fromEntries(
  ALL_SECTION_IDS.map((id) => [id, id === 'identity' || id === 'registration']),
);
/** Registering: every part of the patron open. */
export const CREATE_EXPANDED_SECTIONS: Record<string, boolean> = Object.fromEntries(
  ALL_SECTION_IDS.map((id) => [id, SECTION_GROUPS[id] === 'patron']),
);
