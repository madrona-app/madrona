/** Asking for something on interlibrary loan, as its form has it. */
import type { IllForWhom } from '../../lib/api/illRequests';

export type ForWhomForm = Record<keyof IllForWhom, string>;

const KEYS: (keyof IllForWhom)[] = [
  'patron_name', 'patron_barcode', 'patron_email', 'patron_phone', 'needed_by', 'note', 'staff_note',
];

export const forWhomFormOf = (r?: Partial<IllForWhom>): ForWhomForm =>
  Object.fromEntries(KEYS.map((k) => [k, r?.[k] ?? ''])) as ForWhomForm;

export const forWhomOf = (form: ForWhomForm): IllForWhom =>
  Object.fromEntries(KEYS.map((k) => [k, form[k].trim() || null])) as unknown as IllForWhom;

/** Today, where whoever is looking is: what a date field calls it. */
export function todayHere(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}
