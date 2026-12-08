/**
 * Interlibrary loan (Bridge): the directory of libraries, the library systems
 * they are searched through, the interlibrary loan systems of those outside the
 * group, and searching them all at once.
 * Backend: routers/ill_libraries.py, routers/ill_systems.py, routers/ill_search.py.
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
  loan_days: number | null;
  formats_not_lent: string[];
  /** Whether it is emailed about its requests. */
  notify: IllNotify;
  /** What its readers may ask for themselves, and whether they are emailed. Null: as the group does. */
  reader_requests: IllReaderRequests | null;
  email_readers: boolean | null;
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
  | 'admin_note' | 'outside' | 'system_id' | 'symbol'
>>;

export interface IllMe {
  /** Runs interlibrary loan: may act for every library. */
  everything: boolean;
  libraries: { library_id: string; name: string; code: string; is_manager: boolean }[];
}

export interface IllPerson { user_id: string; name: string; email: string }

export const illKeys = {
  all: (orgId: string) => ['ill', orgId] as const,
  me: (orgId: string) => ['ill', orgId, 'me'] as const,
  libraries: (orgId: string) => ['ill', orgId, 'libraries'] as const,
  library: (orgId: string, id: string) => ['ill', orgId, 'libraries', id] as const,
  connections: (orgId: string) => ['ill', orgId, 'connections'] as const,
  systems: (orgId: string) => ['ill', orgId, 'systems'] as const,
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
export const illSearchAt = (orgId: string) => `${base(orgId)}/search/stream`;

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
  const response = await fetch(`${API_BASE_URL}${at}?${params}`, {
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
