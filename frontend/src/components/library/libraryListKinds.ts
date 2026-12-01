/**
 * The library's own short lists, as LibraryLists.tsx shows them: what each is
 * called, how its entries are counted, and who may change it.
 */
import type { LibraryType, LibraryTypeKind } from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';

/** What one list is called and how its entries are counted. */
export interface ListKind {
  kind: LibraryTypeKind;
  /** "material type" */
  noun: string;
  heading: string;
  about: string;
  examples: string;
  /** Column heading for the count: "Copies". */
  countLabel: string;
  count: (entry: LibraryType) => number;
  /** "12 copies have" */
  countHave: (n: number) => string;
  /** "describing a copy" */
  offeredWhen: string;
  permissions: { create: string; edit: string; delete: string };
  /** Patron categories: how long a registration lasts. */
  hasPeriod?: boolean;
  /** Patron categories: whether its patrons belong to the library (internal users). */
  hasAssociation?: boolean;
  /** Patron categories: how many holds its patrons may have open at once. */
  hasHoldLimit?: boolean;
}

const copiesHave = (n: number) => `${formatNumber(n)} ${n === 1 ? 'copy has' : 'copies have'}`;

export const MATERIAL_TYPES: ListKind = {
  kind: 'material-types',
  noun: 'material type',
  heading: 'Material types',
  about: 'What a copy is. An audiobook may be held on CD and on cartridge: each copy says which.',
  examples: 'For example: book, braille volume, audio CD, digital cartridge, map.',
  countLabel: 'Copies',
  count: (t) => t.item_count ?? 0,
  countHave: copiesHave,
  offeredWhen: 'describing a copy',
  permissions: { create: 'library.create', edit: 'library.edit', delete: 'library.delete' },
};

export const LOAN_TYPES: ListKind = {
  kind: 'loan-types',
  noun: 'loan type',
  heading: 'Loan types',
  about: 'How a copy lends. A copy can also have a loan type for now, such as a reserve-shelf loan; circulation rules will use both.',
  examples: 'For example: standard loan, short loan, reading room only.',
  countLabel: 'Copies',
  count: (t) => t.item_count ?? 0,
  countHave: copiesHave,
  offeredWhen: 'describing a copy',
  permissions: { create: 'library.create', edit: 'library.edit', delete: 'library.delete' },
};

export const PATRON_CATEGORIES: ListKind = {
  kind: 'patron-categories',
  noun: 'patron category',
  heading: 'Patron categories',
  about: 'What kind of patron someone is, and how long their registration lasts. Circulation rules will use it.',
  examples: 'For example: visiting researcher, staff, student, reader by post.',
  countLabel: 'Patrons',
  count: (t) => t.patron_count ?? 0,
  countHave: (n) => `${formatNumber(n)} ${n === 1 ? 'patron has' : 'patrons have'}`,
  offeredWhen: 'registering a patron',
  permissions: { create: 'library.patrons.edit', edit: 'library.patrons.edit', delete: 'library.patrons.edit' },
  hasPeriod: true,
  hasAssociation: true,
  hasHoldLimit: true,
};

/** How reading-room statistics count a category's patrons. */
export const userKind = (associated: boolean | undefined) => (associated ? 'Internal' : 'External');

/** "5 at once", or no limit. */
export const formatHoldLimit = (n: number | null | undefined) => (n ? `${formatNumber(n)} at once` : 'No limit');

/** "12 months", "1 year", "18 months". */
export function formatPeriod(months: number | null | undefined): string {
  if (!months) return 'Does not end';
  if (months % 12 === 0) return `${months / 12} ${months === 12 ? 'year' : 'years'}`;
  return `${months} ${months === 1 ? 'month' : 'months'}`;
}
