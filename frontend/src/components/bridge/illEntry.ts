/** A library's entry in the interlibrary loan directory, as its form has it. */
import type { IllLibrary, IllLibraryFields, IllLibraryKind, IllNotify, IllReaderRequests } from '../../lib/api/ill';

export const DAYS = [
  ['mon', 'Monday'], ['tue', 'Tuesday'], ['wed', 'Wednesday'], ['thu', 'Thursday'], ['fri', 'Friday'],
  ['sat', 'Saturday'], ['sun', 'Sunday'],
] as const;

export interface LibraryForm {
  name: string;
  code: string;
  kind: IllLibraryKind;
  is_active: boolean;
  lends: boolean;
  borrows: boolean;
  connector_instance_id: string;
  branch_codes: string;
  /** It isn't one of the group; and the system it is then reached through. */
  outside: boolean;
  system_id: string;
  symbol: string;
  contact_name: string;
  email: string;
  phone: string;
  website: string;
  street: string;
  city: string;
  state: string;
  postal_code: string;
  courier_stop: string;
  delivery_note: string;
  hours: Record<string, string>;
  lending_policy: string;
  /** Empty: as the group says. */
  loan_days: string;
  max_renewals: string;
  renewal_days: string;
  lend_at_once: string;
  reader_limit: string;
  formats_not_lent: string[];
  notify: IllNotify;
  /** Empty: as the group does. */
  reader_requests: IllReaderRequests | '';
  email_readers: 'yes' | 'no' | '';
  admin_note: string;
}

const TEXT = [
  'contact_name', 'email', 'phone', 'website', 'street', 'city', 'state', 'postal_code', 'courier_stop', 'delivery_note',
  'lending_policy',
] as const;

type NumberKey = 'loan_days' | 'max_renewals' | 'renewal_days' | 'lend_at_once' | 'reader_limit';

export const LIBRARY_NUMBERS: Record<NumberKey, { label: string; hint?: string; min: number; max: number }> = {
  loan_days: { label: 'Days it lends for', min: 1, max: 365 },
  max_renewals: { label: 'Times a loan can be renewed', hint: '0 for never.', min: 0, max: 20 },
  renewal_days: { label: 'Days a renewal adds', min: 1, max: 365 },
  lend_at_once: { label: 'Requests at once', hint: 'With this many to answer or send, it’s asked after the others. Left empty, however many it has.', min: 1, max: 500 },
  reader_limit: { label: 'Things each can ask for at once', min: 1, max: 100 },
};
const NUMBER_KEYS = Object.keys(LIBRARY_NUMBERS) as NumberKey[];

export function libraryFormOf(l?: IllLibrary): LibraryForm {
  return {
    name: l?.name ?? '',
    code: l?.code ?? '',
    kind: l?.kind ?? 'public',
    is_active: l?.is_active ?? true,
    lends: l?.lends ?? true,
    borrows: l?.borrows ?? true,
    connector_instance_id: l?.connector_instance_id ?? '',
    branch_codes: l?.branch_codes.join(', ') ?? '',
    outside: l?.outside ?? false,
    system_id: l?.system_id ?? '',
    symbol: l?.symbol ?? '',
    ...(Object.fromEntries(TEXT.map((k) => [k, l?.[k] ?? ''])) as Record<(typeof TEXT)[number], string>),
    hours: l?.hours ?? {},
    ...(Object.fromEntries(NUMBER_KEYS.map((k) => [k, l?.[k] == null ? '' : String(l[k])])) as Record<NumberKey, string>),
    formats_not_lent: l?.formats_not_lent ?? [],
    notify: l?.notify ?? 'each',
    reader_requests: l?.reader_requests ?? '',
    email_readers: l?.email_readers == null ? '' : l.email_readers ? 'yes' : 'no',
    admin_note: l?.admin_note ?? '',
  };
}

/** What to save. Its own manager leaves what takes running interlibrary loan. */
export function libraryFieldsOf(form: LibraryForm, everything: boolean): IllLibraryFields {
  const fields: IllLibraryFields = {
    lends: form.lends,
    borrows: form.borrows,
    ...Object.fromEntries(TEXT.map((k) => [k, form[k].trim() || null])),
    hours: form.hours,
    ...Object.fromEntries(NUMBER_KEYS.map((k) => [k, form[k].trim() ? Number(form[k]) : null])),
    formats_not_lent: form.formats_not_lent,
    notify: form.notify,
    reader_requests: form.reader_requests || null,
    email_readers: form.email_readers ? form.email_readers === 'yes' : null,
  };
  if (!everything) return fields;
  return {
    ...fields,
    name: form.name.trim(),
    code: form.code.trim(),
    kind: form.kind,
    is_active: form.is_active,
    // One in the group is searched; one outside it, reached through another system.
    connector_instance_id: (!form.outside && form.connector_instance_id) || null,
    branch_codes: form.outside ? [] : form.branch_codes.split(',').map((c) => c.trim()).filter(Boolean),
    outside: form.outside,
    system_id: (form.outside && form.system_id) || null,
    symbol: form.symbol.trim() || null,
    admin_note: form.admin_note.trim() || null,
  };
}

/** What is wrong with the form, if anything is. */
export function libraryProblem(form: LibraryForm): string {
  if (!form.name.trim() || !form.code.trim()) return 'Give the library’s name and its code.';
  const wrong = NUMBER_KEYS.find((k) => {
    const said = form[k].trim();
    return said && (!/^\d+$/.test(said) || Number(said) < LIBRARY_NUMBERS[k].min || Number(said) > LIBRARY_NUMBERS[k].max);
  });
  if (!wrong) return '';
  const { label, min, max } = LIBRARY_NUMBERS[wrong];
  return `${label}: give a number from ${min} to ${max}, or leave it empty.`;
}
