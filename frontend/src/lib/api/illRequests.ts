/**
 * Interlibrary loan: its requests, whom each library would rather
 * ask, the settings every library shares, what is printed, and reports.
 * Backend: routers/ill_requests.py, ill_systems.py, ill_print.py, ill_reports.py.
 */
import { apiFetch } from '../apiClient';
import { illKeys, type IllAvailability, type IllReaderRequests, type IllSystemKind } from './ill';

const base = (orgId: string) => `/organizations/${orgId}/ill`;

export type IllStatus =
  | 'review' | 'asking' | 'unfilled' | 'sending' | 'shipped' | 'received' | 'returned' | 'done' | 'cancelled' | 'lost';
export type IllSide = 'borrower' | 'lender';
export type IllListSide = 'borrowing' | 'lending';
export type IllRefusal =
  | 'not_on_shelf' | 'in_use' | 'not_lent' | 'not_owned' | 'poor_condition' | 'on_order' | 'closed' | 'other';
export type IllActionName =
  | 'approve' | 'lenders' | 'cancel' | 'receive' | 'collect' | 'ask_renewal' | 'return' | 'will_send' | 'cannot'
  | 'ship' | 'renew' | 'refuse_renewal' | 'complete' | 'lost' | 'message' | 'undo' | 'pass_on';

export interface IllLibraryName { library_id: string; name: string; code: string }

/** A library to ask, as the search found it. */
export interface IllLenderIn {
  library_id: string;
  status?: IllAvailability;
  call_number?: string | null;
  location?: string | null;
}

export interface IllRouteLender extends IllLibraryName {
  status: IllAvailability;
  call_number: string | null;
  location: string | null;
  preferred: boolean;
  closed_until: string | null;
  why: 'own' | 'not_lending' | 'blocked' | 'format' | 'not_lent' | 'limit' | null;
}

export interface IllRequestRow {
  request_id: string;
  number: number;
  status: IllStatus;
  title: string;
  author: string | null;
  format: string;
  format_label: string;
  year: number | null;
  borrower: IllLibraryName;
  lender: IllLibraryName | null;
  /** Who it's for: told only to the staff of the library borrowing it. */
  patron_name: string | null;
  /** Whether whoever asked is told who it's for, and may change it. */
  sees_reader: boolean;
  placed_by: 'staff' | 'patron';
  /** Placed by its reader, whose card and PIN their library's system knew. */
  reader_checked: boolean;
  needed_by: string | null;
  respond_by: string | null;
  due_on: string | null;
  overdue: boolean;
  call_number: string | null;
  location: string | null;
  renewal: 'asked' | 'yes' | 'no' | null;
  unread: boolean;
  sides: IllSide[];
  /** Which of those have something to do about it. */
  to_do: IllSide[];
  created_at: string;
  updated_at: string;
}

export interface IllAttempt {
  library: IllLibraryName;
  status: 'queued' | 'asked' | 'yes' | 'no' | 'expired' | 'withdrawn';
  call_number: string | null;
  location: string | null;
  asked_at: string | null;
  respond_by: string | null;
  answered_at: string | null;
  reason: IllRefusal | null;
  note: string | null;
}

export interface IllEvent {
  at: string;
  what: string;
  library: string | null;
  who: string | null;
  detail: Record<string, unknown>;
}

export interface IllMessage {
  message_id: string;
  at: string;
  library: string | null;
  who: string | null;
  side: IllSide | null;
  body: string;
}

/** Of a request to or from a library outside the group. */
export interface IllOutside {
  /** Which of the request's libraries that is. */
  side: IllSide;
  library: string;
  /** The kind of system it is reached through: none, if it is by hand. */
  how: IllSystemKind | null;
  system: string | null;
  /** What the request is called there, and how it is getting on. */
  number: string | null;
  status: string | null;
  /** Where to ask for it there. */
  link: string | null;
  /** What its system hasn't been told. */
  unsent: { message_id: string; what: string; failed: boolean; why: string | null }[];
}

export interface IllRequest extends IllRequestRow {
  publisher: string | null;
  edition: string | null;
  isbns: string[];
  oclc: string | null;
  lccn: string | null;
  note: string | null;
  item_barcode: string | null;
  renewals: number;
  collected_at: string | null;
  shipped_at: string | null;
  received_at: string | null;
  returned_at: string | null;
  closed_at: string | null;
  patron_barcode: string | null;
  patron_email: string | null;
  patron_phone: string | null;
  staff_note: string | null;
  attempts: IllAttempt[];
  events: IllEvent[];
  messages: IllMessage[];
  usual_due_on: string | null;
  outside: IllOutside | null;
  may: IllActionName[];
}

export interface IllForWhom {
  patron_name: string | null;
  patron_barcode: string | null;
  patron_email: string | null;
  patron_phone: string | null;
  needed_by: string | null;
  note: string | null;
  staff_note: string | null;
}

export interface IllRequestDraft extends IllForWhom {
  borrower_id: string;
  title: string;
  author: string | null;
  format: string;
  publisher?: string | null;
  year?: number | null;
  edition?: string | null;
  isbns?: string[];
  oclc?: string | null;
  lccn?: string | null;
  lenders: IllLenderIn[];
  keep_order: boolean;
}

export interface IllActionBody {
  note?: string | null;
  reason?: IllRefusal;
  due_on?: string | null;
  item_barcode?: string | null;
  /** What a library outside the group calls it. */
  outside_id?: string | null;
  side?: IllSide;
  lenders?: IllLenderIn[];
  keep_order?: boolean;
}

export interface IllListQuery {
  side: IllListSide;
  library?: string;
  show?: 'todo' | 'open' | 'closed' | 'all';
  status?: IllStatus | IllStatus[];
  q?: string;
  limit?: number;
  offset?: number;
}

export interface IllCounts {
  borrowing: { todo: number; by_status: Partial<Record<IllStatus, number>> };
  lending: { todo: number; by_status: Partial<Record<IllStatus, number>> };
}

export interface IllPreferences { preferred: IllLibraryName[]; blocked: IllLibraryName[]; may_edit: boolean }

export interface IllSettings {
  respond_days: number;
  /** The same, for a library outside the group. */
  outside_days: number;
  loan_days: number;
  renewal_days: number;
  max_renewals: number;
  max_lenders: number;
  spread_requests: boolean;
  /** A search shows each edition of something by itself. */
  editions_apart: boolean;
  forget_patron_days: number;
  /** Whether readers have pages of their own, and where they are. */
  reader_pages: boolean;
  reader_address: string;
  reader_requests: IllReaderRequests;
  /** How much a reader may have asked for at once. */
  reader_limit: number;
  reader_note: string | null;
  email_readers: boolean;
}

export type IllPrintKind = 'list' | 'straps' | 'labels';

export interface IllPrint {
  kind: IllPrintKind;
  requests: string[];
  paper?: 'letter' | 'a4';
  /** For labels: the sheet, and the first label of it to print on. */
  sheet?: string;
  start_at?: number;
  /** For straps: say which reader it is for. */
  reader?: boolean;
}

export interface IllSheet { key: string; name: string; per_sheet: number }

export interface IllReportAbout {
  key: string;
  title: string;
  about: string;
  /** Whether it is of a period, rather than as things are now. */
  period: boolean;
}

export interface IllReportColumn { key: string; label: string; kind: 'text' | 'number' | 'days' | 'percent' | 'date' }

export type IllReportRow = Record<string, string | number | null>;

export interface IllReport extends IllReportAbout {
  start: string;
  end: string;
  columns: IllReportColumn[];
  rows: IllReportRow[];
  totals: IllReportRow | null;
  /** How many rows there are: those here are the first of them. */
  count: number;
}

export interface IllReportQuery { start: string; end: string; library: string }

export const illRequestKeys = {
  all: (orgId: string) => [...illKeys.all(orgId), 'requests'] as const,
  list: (orgId: string, query: IllListQuery) => [...illKeys.all(orgId), 'requests', 'list', query] as const,
  counts: (orgId: string, library: string) => [...illKeys.all(orgId), 'requests', 'counts', library] as const,
  one: (orgId: string, id: string) => [...illKeys.all(orgId), 'requests', 'one', id] as const,
  route: (orgId: string, borrower: string, format: string, lenders: IllLenderIn[]) =>
    [...illKeys.all(orgId), 'route', borrower, format, lenders] as const,
  preferences: (orgId: string, library: string) => [...illKeys.all(orgId), 'preferences', library] as const,
  settings: (orgId: string) => [...illKeys.all(orgId), 'settings'] as const,
  sheets: (orgId: string) => [...illKeys.all(orgId), 'sheets'] as const,
  reports: (orgId: string) => [...illKeys.all(orgId), 'reports'] as const,
  report: (orgId: string, key: string, query: IllReportQuery) => [...illKeys.all(orgId), 'reports', key, query] as const,
};

export function getIllRequests(orgId: string, query: IllListQuery) {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    for (const each of Array.isArray(v) ? v : [v]) if (each !== undefined && each !== '') params.append(k, String(each));
  }
  return apiFetch<{ items: IllRequestRow[]; total: number }>(`${base(orgId)}/requests?${params}`);
}

export const getIllCounts = (orgId: string, library: string) =>
  apiFetch<IllCounts>(`${base(orgId)}/requests/counts${library ? `?library=${library}` : ''}`);

export const getIllRequest = (orgId: string, id: string) => apiFetch<IllRequest>(`${base(orgId)}/requests/${id}`);

export const placeIllRequest = (orgId: string, draft: IllRequestDraft) =>
  apiFetch<IllRequest>(`${base(orgId)}/requests`, { method: 'POST', body: JSON.stringify(draft) });

export const changeIllRequest = (orgId: string, id: string, fields: Partial<IllForWhom> & { due_on?: string; item_barcode?: string | null }) =>
  apiFetch<IllRequest>(`${base(orgId)}/requests/${id}`, { method: 'PATCH', body: JSON.stringify(fields) });

/** Do something to ``request``, as it was when it was decided on. */
export const doToIllRequest = (
  orgId: string, request: Pick<IllRequest, 'request_id' | 'status' | 'lender'>, action: IllActionName, body: IllActionBody = {},
) =>
  apiFetch<IllRequest>(`${base(orgId)}/requests/${request.request_id}/${action}`, {
    method: 'POST',
    body: JSON.stringify({ ...body, status: request.status, lender_id: request.lender?.library_id ?? null }),
  });

/** Try again to tell another system something it wasn't told; or leave it, now that someone has. */
export const tellIllSystem = (orgId: string, id: string, messageId: string, what: 'again' | 'drop') =>
  apiFetch<IllRequest>(`${base(orgId)}/requests/${id}/unsent/${messageId}/${what}`, { method: 'POST' });

export const readIllMessages = (orgId: string, id: string) =>
  apiFetch(`${base(orgId)}/requests/${id}/read`, { method: 'POST' });

export const routeIllRequest = (orgId: string, borrowerId: string, format: string, lenders: IllLenderIn[]) =>
  apiFetch<{ lenders: IllRouteLender[]; left_out: IllRouteLender[] }>(`${base(orgId)}/route`, {
    method: 'POST',
    body: JSON.stringify({ borrower_id: borrowerId, format, lenders }),
  });

export const getIllPreferences = (orgId: string, libraryId: string) =>
  apiFetch<IllPreferences>(`${base(orgId)}/libraries/${libraryId}/lenders`);

export const setIllPreferences = (orgId: string, libraryId: string, preferred: string[], blocked: string[]) =>
  apiFetch<IllPreferences>(`${base(orgId)}/libraries/${libraryId}/lenders`, {
    method: 'PUT',
    body: JSON.stringify({ preferred, blocked }),
  });

export const getIllSettings = (orgId: string) => apiFetch<IllSettings>(`${base(orgId)}/settings`);

export const changeIllSettings = (orgId: string, fields: Partial<Omit<IllSettings, 'reader_address'>>) =>
  apiFetch<IllSettings>(`${base(orgId)}/settings`, { method: 'PATCH', body: JSON.stringify(fields) });

export const getIllSheets = (orgId: string) => apiFetch<{ items: IllSheet[] }>(`${base(orgId)}/print/sheets`);

export const printIll = (orgId: string, what: IllPrint) =>
  apiFetch<Blob>(`${base(orgId)}/print`, { method: 'POST', body: JSON.stringify(what) });

export const getIllReports = (orgId: string) => apiFetch<{ items: IllReportAbout[] }>(`${base(orgId)}/reports`);

const reportUrl = (orgId: string, key: string, query: IllReportQuery, more: Record<string, string> = {}) => {
  const given = Object.entries({ ...query, ...more }).filter(([, v]) => v);
  return `${base(orgId)}/reports/${key}?${new URLSearchParams(given)}`;
};

export const getIllReport = (orgId: string, key: string, query: IllReportQuery) =>
  apiFetch<IllReport>(reportUrl(orgId, key, query));

export const getIllReportFile = (orgId: string, key: string, query: IllReportQuery) =>
  apiFetch<Blob>(reportUrl(orgId, key, query, { format: 'csv' }));
