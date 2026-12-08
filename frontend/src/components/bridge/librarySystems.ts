/**
 * The library systems Bridge connects to for interlibrary loan, and what each
 * is usually like: choosing one in the form fills these in.
 * Backend: connectors/core/library_system.py.
 */

export const LIBRARY_SYSTEM_KEY = 'library-system';
/** What a saved password is shown as (routers/connectors.py). */
export const REDACTED = '***REDACTED***';

export const COPY_SUBFIELDS = [
  ['library', 'Library code'],
  ['status', 'Status'],
  ['due', 'Due date'],
  ['call_number', 'Call number'],
  ['location', 'Location'],
  ['barcode', 'Barcode'],
  ['type', 'Type of item'],
  ['note', 'Note'],
] as const;

type CopySubfield = (typeof COPY_SUBFIELDS)[number][0];

export interface LibrarySystemConfig {
  system: string;
  host: string;
  port: string;
  database: string;
  tls: boolean;
  user: string;
  password: string;
  group: string;
  record_syntax: 'usmarc' | 'marcxml' | 'opac';
  search_style: 'each_word' | 'word_list' | 'phrase';
  copies: 'koha' | 'alma' | 'marc' | 'opac' | 'custom' | 'none';
  copy_tag: string;
  copy_subfields: Record<CopySubfield, string>;
  available_when: string;
  seconds: string;
  at_once: string;
}

type Preset = Partial<Pick<LibrarySystemConfig, 'port' | 'database' | 'record_syntax' | 'copies'>>;

const USUAL: Required<Preset> = { port: '210', database: 'Default', record_syntax: 'usmarc', copies: 'marc' };

interface LibrarySystem { label: string; usual?: Preset; hint?: string }

export const LIBRARY_SYSTEMS: Record<string, LibrarySystem> = {
  koha: {
    label: 'Koha',
    usual: { database: 'biblios', copies: 'koha' },
    hint: 'A Koha library’s database is usually biblios. Its Z39.50 server has to be open to outside searches.',
  },
  alma: {
    label: 'Ex Libris Alma',
    usual: { port: '1921', copies: 'alma', database: '' },
    hint: 'The database is the institution’s code, like 01ABC_INST. Ask for availability (AVA fields) to be added to its Z39.50 records.',
  },
  apollo: { label: 'Biblionix Apollo', hint: 'Biblionix gives out the address, port and database.' },
  destiny: { label: 'Follett Destiny', hint: 'Destiny’s Z39.50 server is turned on in Destiny’s own settings, which show the address.' },
  evergreen: { label: 'Evergreen' },
  libraryworld: { label: 'LibraryWorld', hint: 'LibraryWorld gives out the address, port and database.' },
  madrona: { label: 'Madrona Library', hint: 'In that library’s Madrona, Library settings gives the address and the database.' },
  opals: { label: 'OPALS', hint: 'The library’s OPALS support gives out the address, port and database.' },
  polaris: { label: 'Polaris' },
  sierra: { label: 'Sierra', usual: { database: 'innopac', record_syntax: 'opac', copies: 'opac' } },
  symphony: { label: 'SirsiDynix Symphony', usual: { port: '2200', database: 'unicorn' } },
  verso: { label: 'Auto-Graphics VERSO', hint: 'Auto-Graphics gives out the address, port and database.' },
  other: { label: 'Another system' },
};

export const usualFor = (system: string): Required<Preset> => ({ ...USUAL, ...LIBRARY_SYSTEMS[system]?.usual });

const NO_SUBFIELDS = Object.fromEntries(COPY_SUBFIELDS.map(([k]) => [k, ''])) as Record<CopySubfield, string>;

export const NEW_CONFIG: LibrarySystemConfig = {
  system: 'koha', host: '', tls: false, user: '', password: '', group: '', search_style: 'each_word',
  copy_tag: '', copy_subfields: NO_SUBFIELDS, available_when: '', seconds: '10', at_once: '4', ...usualFor('koha'),
};

/** The form, from a saved connection. Its password is never sent back. */
export function formOf(saved: Record<string, unknown>): LibrarySystemConfig {
  const text = (k: string, otherwise = '') => (saved[k] == null ? otherwise : String(saved[k]));
  const fields = (saved.copy_fields ?? {}) as Record<string, unknown>;
  return {
    ...NEW_CONFIG,
    system: text('system', 'other'),
    host: text('host'),
    port: text('port', '210'),
    database: text('database'),
    tls: saved.tls === true,
    user: text('user'),
    group: text('group'),
    record_syntax: text('record_syntax', 'usmarc') as LibrarySystemConfig['record_syntax'],
    search_style: text('search_style', 'each_word') as LibrarySystemConfig['search_style'],
    copies: text('copies', 'marc') as LibrarySystemConfig['copies'],
    copy_tag: fields.tag ? String(fields.tag) : '',
    copy_subfields: Object.fromEntries(
      COPY_SUBFIELDS.map(([k]) => [k, fields[k] ? String(fields[k]) : '']),
    ) as Record<CopySubfield, string>,
    available_when: Array.isArray(fields.available_when) ? fields.available_when.join(', ') : '',
    seconds: text('seconds', '10'),
    at_once: text('at_once', '4'),
  };
}

const number = (v: string) => (/^\d+$/.test(v.trim()) ? Number(v.trim()) : undefined);

/** What is saved. Everything is sent, so that what was cleared is cleared. */
export function configOf(form: LibrarySystemConfig, password: 'keep' | 'clear' | 'set'): Record<string, unknown> {
  const or = (v: string) => v.trim() || null;
  const config: Record<string, unknown> = {
    system: form.system,
    host: form.host.trim(),
    port: number(form.port) ?? 0,
    database: form.database.trim(),
    tls: form.tls,
    user: or(form.user),
    password: password === 'keep' ? REDACTED : password === 'set' ? form.password : null,
    group: or(form.group),
    record_syntax: form.copies === 'opac' ? 'opac' : form.record_syntax,
    search_style: form.search_style,
    copies: form.copies,
    copy_fields: form.copies !== 'custom' ? null : {
      tag: form.copy_tag.trim(),
      ...Object.fromEntries(COPY_SUBFIELDS.map(([k]) => [k, form.copy_subfields[k].trim().toLowerCase() || null])),
      available_when: form.available_when.split(',').map((w) => w.trim()).filter(Boolean),
    },
    seconds: number(form.seconds) ?? 0,
    at_once: number(form.at_once) ?? 0,
  };
  return config;
}

/** Choosing another system fills in what it is usually like, over what the
 *  last one chosen filled in; what was typed stays. */
export function withSystem(form: LibrarySystemConfig, system: string): LibrarySystemConfig {
  const was = usualFor(form.system);
  const next = usualFor(system);
  const out = { ...form, system };
  if (form.port === was.port) out.port = next.port;
  if (form.database === was.database || !form.database) out.database = next.database;
  if (form.copies === was.copies) out.copies = next.copies;
  if (form.record_syntax === was.record_syntax) out.record_syntax = next.record_syntax;
  return out;
}
