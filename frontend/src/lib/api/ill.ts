/**
 * Interlibrary loan: the directory of libraries, the library systems
 * they are searched through, the interlibrary loan systems of those outside the
 * group, searching them all at once, and the shared catalog.
 * Backend: routers/ill_libraries.py, routers/ill_systems.py, routers/ill_search.py, routers/ill_catalogs.py.
 */
import { ApiError, API_BASE_URL, apiFetch, getRoleOverride } from '../apiClient';

const base = (orgId: string) => `/organizations/${orgId}/ill`;

// ── The directory ──────────────────────────────────────────────────────────

export type IllLibraryKind = 'public' | 'school' | 'academic' | 'special' | 'other';

export const ILL_KIND_LABELS: Record<IllLibraryKind, string> = {
  public: 'Public',
  school: 'School',
  academic: 'College or university',
  special: 'Special',
  other: 'Other',
};

/** What a title is: services/ill_search.py FORMATS. */
export const ILL_FORMATS: Record<string, string> = {
  book: 'Book',
  large_print: 'Large print',
  braille: 'Braille',
  audiobook: 'Audiobook',
  music: 'Music recording',
  dvd: 'DVD',
  bluray: 'Blu-ray',
  video: 'Video',
  periodical: 'Magazine or journal',
  score: 'Music score',
  map: 'Map',
  software: 'Software or game',
  kit: 'Kit',
  object: 'Object or equipment',
  manuscript: 'Manuscript',
  ebook: 'E-book',
  eaudio: 'Online audio',
  evideo: 'Online video',
  online: 'Online resource',
  other: 'Other',
};

export type IllNotify = 'each' | 'daily' | 'never';

export const ILL_NOTIFY_LABELS: Record<IllNotify, string> = {
  each: 'Each time something happens',
  daily: 'Once a day, if there’s something to do',
  never: 'Never',
};

/** Whether readers may ask for things themselves. */
export type IllReaderRequests = 'off' | 'review' | 'direct';

export const ILL_READER_LABELS: Record<IllReaderRequests, string> = {
  off: 'No: they ask at their library',
  review: 'Yes, and their library looks at each first',
  direct: 'Yes, and other libraries are asked at once',
};

export interface IllClosure {
  closure_id: string;
  /** Null: every library is closed. */
  library_id: string | null;
  starts_on: string;
  ends_on: string;
  reason: string | null;
}

export interface IllLibrarySummary {
  library_id: string;
  name: string;
  code: string;
  kind: IllLibraryKind;
  city: string | null;
  state: string | null;
  lends: boolean;
  borrows: boolean;
  is_active: boolean;
  /** Whether it isn't one of the group. */
  outside: boolean;
  /** The last day it is closed, if it is closed today. */
  closed_until: string | null;
  /** Whether its catalog is searched. */
  searched: boolean;
  contact_name: string | null;
  email: string | null;
  phone: string | null;
  courier_stop: string | null;
}

export interface IllStaffMember {
  user_id: string;
  name: string;
  email: string;
  is_manager: boolean;
}

export interface IllLibrary extends IllLibrarySummary {
  connector_instance_id: string | null;
  connection_name: string | null;
  branch_codes: string[];
  /** The interlibrary loan system it is reached through, if it is outside the group. */
  system_id: string | null;
  system_name: string | null;
  /** What other systems know it by, like ISIL:US-MB. */
  symbol: string | null;
  website: string | null;
  street: string | null;
  postal_code: string | null;
  delivery_note: string | null;
  hours: Record<string, string>;
  lending_policy: string | null;
  /** How long it lends for, how often that can be renewed and for how long. Null: as the group says. */
  loan_days: number | null;
  max_renewals: number | null;
  renewal_days: number | null;
  /** With this many requests to see to, it is asked after the others. */
  lend_at_once: number | null;
  formats_not_lent: string[];
  /** Whether it is emailed about its requests. */
  notify: IllNotify;
  /** What its readers may ask for themselves, how much at once, and whether they are emailed. Null: as the group does. */
  reader_requests: IllReaderRequests | null;
  email_readers: boolean | null;
  reader_limit: number | null;
  /** Whether its library system checks its readers' cards. */
  checks_cards: boolean;
  closures: IllClosure[];
  staff: IllStaffMember[];
  admin_note: string | null;
  may_edit: boolean;
  may_manage: boolean;
  created_at: string;
  updated_at: string;
}

/** What can be changed of a library; only what is sent is. */
export type IllLibraryFields = Partial<Pick<
  IllLibrary,
  | 'name' | 'code' | 'kind' | 'connector_instance_id' | 'branch_codes' | 'lends' | 'borrows' | 'is_active'
  | 'contact_name' | 'email' | 'phone' | 'website' | 'street' | 'city' | 'state' | 'postal_code' | 'courier_stop'
  | 'delivery_note' | 'hours' | 'lending_policy' | 'loan_days' | 'formats_not_lent' | 'notify' | 'reader_requests' | 'email_readers'
  | 'max_renewals' | 'renewal_days' | 'lend_at_once' | 'reader_limit'
  | 'admin_note' | 'outside' | 'system_id' | 'symbol'
>>;

export interface IllMe {
  /** Runs interlibrary loan: may act for every library. */
  everything: boolean;
  libraries: { library_id: string; name: string; code: string; is_manager: boolean }[];
  /** There are libraries to borrow from: interlibrary loan has been set up. */
  in_use: boolean;
}

export interface IllPerson { user_id: string; name: string; email: string }

export const illKeys = {
  all: (orgId: string) => ['ill', orgId] as const,
  me: (orgId: string) => ['ill', orgId, 'me'] as const,
  libraries: (orgId: string) => ['ill', orgId, 'libraries'] as const,
  library: (orgId: string, id: string) => ['ill', orgId, 'libraries', id] as const,
  connections: (orgId: string) => ['ill', orgId, 'connections'] as const,
  connection: (orgId: string, id: string) => ['ill', orgId, 'connections', id] as const,
  systems: (orgId: string) => ['ill', orgId, 'systems'] as const,
  catalogs: (orgId: string) => ['ill', orgId, 'catalogs'] as const,
  people: (orgId: string, q: string) => ['ill', orgId, 'people', q] as const,
};

export const getIllMe = (orgId: string) => apiFetch<IllMe>(`${base(orgId)}/me`);

export const getIllLibraries = (orgId: string) =>
  apiFetch<{ items: IllLibrarySummary[]; closures: IllClosure[] }>(`${base(orgId)}/libraries`);

export const getIllLibrary = (orgId: string, id: string) => apiFetch<IllLibrary>(`${base(orgId)}/libraries/${id}`);

export const addIllLibrary = (orgId: string, fields: IllLibraryFields) =>
  apiFetch<IllLibrary>(`${base(orgId)}/libraries`, { method: 'POST', body: JSON.stringify(fields) });

export const updateIllLibrary = (orgId: string, id: string, fields: IllLibraryFields) =>
  apiFetch<IllLibrary>(`${base(orgId)}/libraries/${id}`, { method: 'PATCH', body: JSON.stringify(fields) });

export const deleteIllLibrary = (orgId: string, id: string) =>
  apiFetch(`${base(orgId)}/libraries/${id}`, { method: 'DELETE' });

export const setIllStaff = (orgId: string, id: string, staff: { user_id: string; is_manager: boolean }[]) =>
  apiFetch<IllLibrary>(`${base(orgId)}/libraries/${id}/staff`, { method: 'PUT', body: JSON.stringify({ staff }) });

export interface IllClosureDraft { starts_on: string; ends_on: string | null; reason: string | null }

/** Close a library for some days; with no library, all of them. */
export const addIllClosure = (orgId: string, libraryId: string | null, closure: IllClosureDraft) =>
  apiFetch<IllClosure>(libraryId ? `${base(orgId)}/libraries/${libraryId}/closures` : `${base(orgId)}/closures`, {
    method: 'POST',
    body: JSON.stringify(closure),
  });

export const removeIllClosure = (orgId: string, closureId: string) =>
  apiFetch(`${base(orgId)}/closures/${closureId}`, { method: 'DELETE' });

export const getIllPeople = (orgId: string, q: string) =>
  apiFetch<{ items: IllPerson[] }>(`${base(orgId)}/people?${new URLSearchParams({ q })}`);

// ── Connections ────────────────────────────────────────────────────────────

/** A library's own system, or another interlibrary loan system. */
export type IllConnectionType = 'library-system' | 'ill-system';

/** A connection as saved. Its passwords aren't sent back: only whether there are any. */
export interface IllSavedConnection {
  connector_instance_id: string;
  type: IllConnectionType;
  name: string;
  is_active: boolean;
  config: Record<string, unknown>;
}

export const getIllConnection = (orgId: string, id: string) =>
  apiFetch<IllSavedConnection>(`${base(orgId)}/connections/${id}`);

export const createIllConnection = (
  orgId: string, connection: Pick<IllSavedConnection, 'type' | 'name' | 'config'>,
) => apiFetch<IllSavedConnection>(`${base(orgId)}/connections`, { method: 'POST', body: JSON.stringify(connection) });

export const updateIllConnection = (
  orgId: string, id: string, changes: Partial<Pick<IllSavedConnection, 'name' | 'is_active' | 'config'>>,
) => apiFetch<IllSavedConnection>(`${base(orgId)}/connections/${id}`, { method: 'PATCH', body: JSON.stringify(changes) });

export const removeIllConnection = (orgId: string, id: string) =>
  apiFetch(`${base(orgId)}/connections/${id}`, { method: 'DELETE' });

// ── Library systems ────────────────────────────────────────────────────────

export interface IllConnection {
  connector_instance_id: string;
  name: string;
  system: string;
  system_label: string;
  is_active: boolean;
  libraries: string[];
}

export interface IllTryResult {
  /** The same of the server readers' cards are checked with, if it has one. */
  cards: { ok: boolean; message: string } | null;
  /** The same of where its catalog is copied from, if it is. */
  harvest: { ok: boolean; message: string } | null;
  ok: boolean;
  message: string;
  found: number | null;
  read: number | null;
  copies: number | null;
  knows_availability: boolean | null;
  library_codes: string[];
  sample: string[];
}

export const getIllConnections = (orgId: string) =>
  apiFetch<{ items: IllConnection[] }>(`${base(orgId)}/connections`);

export const tryIllConnection = (orgId: string, config: Record<string, unknown>, instanceId?: string) =>
  apiFetch<IllTryResult>(`${base(orgId)}/connections/try`, {
    method: 'POST',
    body: JSON.stringify({ config, connector_instance_id: instanceId ?? null }),
  });

// ── The shared catalog ─────────────────────────────────────────────────────

/** How a catalog is copied into the shared one. */
export type IllHarvest = 'none' | 'oai' | 'url' | 'upload';

/** A library system's catalog: whether it is in the shared one, and whether its connection works. */
export interface IllCatalog {
  connector_instance_id: string;
  name: string;
  system_label: string;
  is_active: boolean;
  libraries: string[];
  /** More than one library's, or only the copies marked with one's codes. */
  divided: boolean;
  /** Whether its system is searched, or only what was copied from it. */
  asked: boolean;
  harvest: IllHarvest;
  status: 'off' | 'waiting' | 'running' | 'done' | 'failed';
  message: string | null;
  /** Records read so far, if it is being copied. */
  read: number;
  /** Records in the shared catalog, and how many of them don't say what copies there are. */
  records: number;
  without_copies: number;
  /** It is searched in the shared catalog. */
  shared: boolean;
  finished_at: string | null;
  succeeded_at: string | null;
  next_at: string | null;
  /** Files waiting to be read. */
  files: string[];
  /** Whether its connection worked when last tried; null if it hasn't been. */
  works: boolean | null;
  check_message: string | null;
  checked_at: string | null;
}

export const getIllCatalogs = (orgId: string) => apiFetch<{ items: IllCatalog[] }>(`${base(orgId)}/catalogs`);

/** Copy a catalog as soon as may be. */
export const copyIllCatalog = (orgId: string, id: string) =>
  apiFetch<IllCatalog>(`${base(orgId)}/catalogs/${id}/copy`, { method: 'POST' });

/** Copy a catalog from a file: all of it, or only what is to be added or changed. */
export const uploadIllCatalog = (orgId: string, id: string, file: File, whole: boolean) => {
  const body = new FormData();
  body.append('file', file);
  body.append('whole', String(whole));
  return apiFetch<IllCatalog>(`${base(orgId)}/catalogs/${id}/file`, { method: 'POST', body });
};

// ── The directory as a spreadsheet ─────────────────────────────────────────

/** A library a file adds or changes. */
export interface IllDirectoryRow {
  line: number;
  code: string;
  name: string;
  what: 'add' | 'change';
  changes: { column: string; before: string; after: string }[];
}

/** What loading a file of libraries did; or, if it was only checked, would do. */
export interface IllDirectoryLoad {
  dry_run: boolean;
  add: number;
  change: number;
  same: number;
  rows: IllDirectoryRow[];
  /** Any, and nothing is changed. */
  problems: { line: number; code: string | null; message: string }[];
  /** Columns that aren't read. */
  ignored: string[];
  /** Email addresses of people who aren't in the organization. */
  strangers: string[];
}

export async function exportIllDirectory(orgId: string): Promise<{ blob: Blob; filename: string }> {
  const result = await apiFetch<Blob | string>(`${base(orgId)}/directory/export`);
  // Spreadsheets read a CSV file as UTF-8 only with a byte-order mark.
  const blob = result instanceof Blob ? result : new Blob([`\ufeff${result.replace(/^\ufeff/, '')}`], { type: 'text/csv;charset=utf-8' });
  return { blob, filename: 'libraries.csv' };
}

/** Load a file of libraries, or only check it. */
export const loadIllDirectory = (orgId: string, file: File, check: boolean) => {
  const body = new FormData();
  body.append('file', file);
  body.append('dry_run', String(check));
  return apiFetch<IllDirectoryLoad>(`${base(orgId)}/directory/load`, { method: 'POST', body });
};

// ── Other interlibrary loan systems ────────────────────────────────────────

export type IllSystemKind = 'iso18626' | 'illiad' | 'openurl';

export interface IllSystem {
  connector_instance_id: string;
  name: string;
  kind: IllSystemKind;
  is_active: boolean;
  /** The libraries reached through it. */
  libraries: string[];
  /** Where it sends its messages, for ISO 18626. */
  address: string | null;
  /** How many messages to it are waiting to be sent, and couldn't be. */
  waiting: number;
  failed: number;
}

export const getIllSystems = (orgId: string) => apiFetch<{ items: IllSystem[] }>(`${base(orgId)}/systems`);

export const tryIllSystem = (orgId: string, config: Record<string, unknown>, instanceId?: string) =>
  apiFetch<{ ok: boolean; message: string }>(`${base(orgId)}/systems/try`, {
    method: 'POST',
    body: JSON.stringify({ config, connector_instance_id: instanceId ?? null }),
  });

// ── Searching ──────────────────────────────────────────────────────────────

export type IllAvailability = 'available' | 'out' | 'not_lent' | 'unknown';

export interface IllHolding {
  library_id: string;
  library: string;
  code: string;
  connection_id: string;
  record_id: string | null;
  call_number: string | null;
  location: string | null;
  copies: number;
  available: number;
  status: IllAvailability;
  due: string | null;
  /** Whether its system was asked. If not, the copy is in the shared catalog, and may or may not be in. */
  checked: boolean;
  /** When it was so, if its system can't be asked: when its catalog was last copied. */
  as_of: string | null;
}

export interface IllTitle {
  key: string;
  title: string;
  subtitle: string | null;
  author: string | null;
  format: string;
  format_label: string;
  year: number | null;
  first_year: number | null;
  edition: string | null;
  publisher: string | null;
  language: string | null;
  isbns: string[];
  lccn: string | null;
  oclc: string | null;
  summary: string | null;
  subjects: string[];
  holdings: IllHolding[];
  libraries: number;
  available_at: number;
}

export interface IllCatalogState {
  connection_id: string;
  name: string;
  /** It is copied into the shared catalog: what it has is found, whether or not its system answers. */
  shared: boolean;
  /** For one that is shared, whether its system has said which of its copies are in. */
  state: 'searching' | 'found' | 'failed';
  found: number;
  shown: number;
  message: string | null;
}

export interface IllResults {
  titles: IllTitle[];
  total: number;
  catalogs: IllCatalogState[];
  searching: number;
  /** There are more titles than these. */
  more: boolean;
  done: boolean;
}

/** A line of the search's answer: ``titles`` are only those new or different; ``order`` is the keys of them all. */
type IllResultsLine = IllResults & { order: string[] };

export interface IllQuery { q: string; title: string; author: string; subject: string; isbn: string }

export const illQueryIsEmpty = (query: IllQuery) => !Object.values(query).some((v) => v.trim());

/** Where an organization's staff search. */
export const illSearchAt = (orgId: string) => `${base(orgId)}/search`;

/** Who has a title that is in the shared catalog, having asked their systems whether it is in. */
export const lookAtIllTitle = (at: string, key: string) =>
  apiFetch<{ holdings: IllHolding[] }>(`${at}/title?${new URLSearchParams({ key })}`);

/**
 * Search every library's catalog. ``onResults`` gets everything found so far,
 * each time more libraries have answered; it is done when they all have.
 * ``at`` is where: for staff, or for readers (illReaders.ts).
 */
export async function searchIll(
  at: string,
  query: IllQuery,
  onResults: (results: IllResults) => void,
  signal?: AbortSignal,
): Promise<void> {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) if (v.trim()) params.set(k, v.trim());
  const role = getRoleOverride();
  const response = await fetch(`${API_BASE_URL}${at}/stream?${params}`, {
    credentials: 'include',
    headers: role ? { 'X-Role-Override': role } : undefined,
    signal,
  });
  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => null);
    throw new ApiError(body?.error?.message || 'The search didn’t work.', response.status, body?.error?.code);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let rest = '';
  let done = false;
  const titles = new Map<string, IllTitle>();
  const hear = (lines: string[]) => {
    let last: IllResultsLine | null = null;
    for (const line of lines) {
      if (!line.trim()) continue;
      last = JSON.parse(line) as IllResultsLine;
      for (const t of last.titles) titles.set(t.key, t);
    }
    if (!last) return;
    const { order, ...results } = last;
    done = results.done;
    onResults({ ...results, titles: order.flatMap((key) => titles.get(key) ?? []) });
  };
  for (;;) {
    const read = await reader.read();
    if (read.done) break;
    rest += decoder.decode(read.value, { stream: true });
    const lines = rest.split('\n');
    rest = lines.pop() ?? '';
    hear(lines);
  }
  hear([rest + decoder.decode()]);
  if (!done) throw new Error('The search stopped before every library answered. Try again.');
}
