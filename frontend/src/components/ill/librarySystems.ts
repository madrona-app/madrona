/**
 * The library systems that interlibrary loan connects to, and what each
 * is usually like: choosing one in the form fills these in.
 * Backend: connectors/core/library_system.py.
 */

import type { IllHarvest } from '../../lib/api/ill';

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
  /** Whether it can be searched from outside. If not, only what was copied is. */
  asked: boolean;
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
  /** Where readers' cards are checked (SIP2). */
  sip_host: string;
  sip_port: string;
  sip_tls: boolean;
  sip_user: string;
  sip_password: string;
  sip_location: string;
  sip_institution: string;
  /** How its catalog is copied into the shared one. */
  harvest: IllHarvest;
  harvest_url: string;
  harvest_set: string;
  harvest_user: string;
  harvest_password: string;
}

export const HARVEST_LABELS: Record<IllHarvest, string> = {
  none: 'It isn’t',
  oai: 'From its OAI-PMH server',
  url: 'From a file at a web address',
  upload: 'From files uploaded here',
};

type Preset = Partial<Pick<LibrarySystemConfig, 'port' | 'database' | 'record_syntax' | 'copies'>>;

const USUAL: Required<Preset> = { port: '210', database: 'Default', record_syntax: 'usmarc', copies: 'marc' };

interface LibrarySystem { label: string; usual?: Preset; hint?: string; oai?: string }

export const LIBRARY_SYSTEMS: Record<string, LibrarySystem> = {
  koha: {
    label: 'Koha',
    usual: { database: 'biblios', copies: 'koha' },
    hint: 'A Koha library’s database is usually biblios. Its Z39.50 server has to be open to outside searches.',
    oai: 'Like https://catalog.example.org/cgi-bin/koha/oai.pl',
  },
  alma: {
    label: 'Ex Libris Alma',
    usual: { port: '1921', copies: 'alma', database: '' },
    hint: 'The database is the institution’s code, like 01ABC_INST. Ask for availability (AVA fields) to be added to its Z39.50 records.',
    oai: 'Like https://example.alma.exlibrisgroup.com/view/oai/01ABC_INST/request',
  },
  apollo: { label: 'Biblionix Apollo', hint: 'Biblionix gives out the address, port and database.' },
  destiny: { label: 'Follett Destiny', hint: 'Destiny’s Z39.50 server is turned on in Destiny’s own settings, which show the address.' },
  evergreen: { label: 'Evergreen', oai: 'Like https://catalog.example.org/opac/extras/oai/biblio' },
  libraryworld: { label: 'LibraryWorld', hint: 'LibraryWorld gives out the address, port and database.' },
  madrona: {
    label: 'Madrona Library',
    usual: { record_syntax: 'opac', copies: 'opac' },
    hint: 'In that library’s Madrona, Library settings gives the address and the database.',
    oai: 'In that library’s Madrona, Library settings gives it.',
  },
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
  system: 'koha', asked: true, host: '', tls: false, user: '', password: '', group: '', search_style: 'each_word',
  copy_tag: '', copy_subfields: NO_SUBFIELDS, available_when: '', seconds: '10', at_once: '4',
  sip_host: '', sip_port: '6001', sip_tls: false, sip_user: '', sip_password: '', sip_location: '', sip_institution: '',
  harvest: 'none', harvest_url: '', harvest_set: '', harvest_user: '', harvest_password: '',
  ...usualFor('koha'),
};

/** The form, from a saved connection. Its passwords are never sent back. */
export function formOf(saved: Record<string, unknown>): LibrarySystemConfig {
  const text = (k: string, otherwise = '') => (saved[k] == null ? otherwise : String(saved[k]));
  const fields = (saved.copy_fields ?? {}) as Record<string, unknown>;
  return {
    ...NEW_CONFIG,
    system: text('system', 'other'),
    asked: saved.asked !== false,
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
    sip_host: text('sip_host'),
    sip_port: text('sip_port', '6001'),
    sip_tls: saved.sip_tls === true,
    sip_user: text('sip_user'),
    sip_location: text('sip_location'),
    sip_institution: text('sip_institution'),
    harvest: text('harvest', 'none') as IllHarvest,
    harvest_url: text('harvest_url'),
    harvest_set: text('harvest_set'),
    harvest_user: text('harvest_user'),
  };
}

const number = (v: string) => (/^\d+$/.test(v.trim()) ? Number(v.trim()) : undefined);

/** What becomes of a saved password. */
export type PasswordChange = 'keep' | 'clear' | 'set';

/** Whether a catalog is copied from an address. */
export const isFetched = (harvest: IllHarvest) => harvest === 'oai' || harvest === 'url';

/** What is saved. Everything is sent, so that what was cleared is cleared. */
export function configOf(
  form: LibrarySystemConfig,
  passwords: Record<'password' | 'sip_password' | 'harvest_password', PasswordChange>,
): Record<string, unknown> {
  const or = (v: string) => v.trim() || null;
  const secret = (change: PasswordChange, typed: string) => (change === 'keep' ? REDACTED : change === 'set' ? typed : null);
  const config: Record<string, unknown> = {
    system: form.system,
    asked: form.asked,
    host: form.host.trim(),
    port: number(form.port) ?? 0,
    database: form.database.trim(),
    tls: form.tls,
    user: or(form.user),
    password: secret(passwords.password, form.password),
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
    sip_host: or(form.sip_host),
    // Nothing is asked of a server that isn't given.
    sip_port: form.sip_host.trim() ? number(form.sip_port) ?? 0 : null,
    sip_tls: form.sip_tls,
    sip_user: or(form.sip_user),
    sip_password: secret(form.sip_host.trim() ? passwords.sip_password : 'clear', form.sip_password),
    sip_location: or(form.sip_location),
    sip_institution: or(form.sip_institution),
    harvest: form.harvest,
    harvest_url: isFetched(form.harvest) ? or(form.harvest_url) : null,
    harvest_set: form.harvest === 'oai' ? or(form.harvest_set) : null,
    harvest_user: isFetched(form.harvest) ? or(form.harvest_user) : null,
    harvest_password: secret(isFetched(form.harvest) ? passwords.harvest_password : 'clear', form.harvest_password),
  };
  if (form.asked) return config;
  // Nothing is said of how to search a system that can't be.
  for (const key of SEARCHING) delete config[key];
  return { ...config, password: null };
}

const SEARCHING = [
  'host', 'port', 'database', 'tls', 'user', 'group', 'record_syntax', 'search_style', 'seconds', 'at_once',
] as const;

/** A system that can't be searched has to be copied, and OPAC records are
 *  only ever an answer to a search. */
const settled = (form: LibrarySystemConfig): LibrarySystemConfig => (form.asked ? form : {
  ...form,
  harvest: form.harvest === 'none' ? 'upload' : form.harvest,
  copies: form.copies === 'opac' ? 'marc' : form.copies,
});

export const withAsked = (form: LibrarySystemConfig, asked: boolean) => settled({ ...form, asked });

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
  return settled(out);
}
