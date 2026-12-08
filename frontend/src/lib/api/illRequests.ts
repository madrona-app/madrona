/**
 * Interlibrary loan (Bridge): its requests, whom each library would rather
 * ask, and the settings every library shares.
 * Backend: routers/ill_requests.py.
 */
import { apiFetch } from '../apiClient';
import { illKeys, type IllAvailability } from './ill';

const base = (orgId: string) => `/organizations/${orgId}/ill`;

export type IllStatus =
  | 'review' | 'asking' | 'unfilled' | 'sending' | 'shipped' | 'received' | 'returned' | 'done' | 'cancelled' | 'lost';
export type IllSide = 'borrower' | 'lender';
export type IllListSide = 'borrowing' | 'lending';
export type IllRefusal =
  | 'not_on_shelf' | 'in_use' | 'not_lent' | 'not_owned' | 'poor_condition' | 'on_order' | 'closed' | 'other';
export type IllActionName =
  | 'approve' | 'lenders' | 'cancel' | 'receive' | 'collect' | 'ask_renewal' | 'return' | 'will_send' | 'cannot'
  | 'ship' | 'renew' | 'refuse_renewal' | 'complete' | 'lost' | 'message' | 'undo';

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
  patron_name: string | null;
  placed_by: 'staff' | 'patron';
  needed_by: string | null;
  respond_by: string | null;
  due_on: string | null;
  overdue: boolean;
  call_number: string | null;
  location: string | null;
  renewal: 'asked' | 'yes' | 'no' | null;
  unread: boolean;
  sides: IllSide[];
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
  side?: IllSide;
  lenders?: IllLenderIn[];
  keep_order?: boolean;
}

export interface IllListQuery {
  side: IllListSide;
  library?: string;
  show?: 'todo' | 'open' | 'closed' | 'all';
  status?: IllStatus;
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
  loan_days: number;
  renewal_days: number;
  max_renewals: number;
  max_lenders: number;
  spread_requests: boolean;
  forget_patron_days: number;
}

export const illRequestKeys = {
  all: (orgId: string) => [...illKeys.all(orgId), 'requests'] as const,
  list: (orgId: string, query: IllListQuery) => [...illKeys.all(orgId), 'requests', 'list', query] as const,
  counts: (orgId: string, library: string) => [...illKeys.all(orgId), 'requests', 'counts', library] as const,
  one: (orgId: string, id: string) => [...illKeys.all(orgId), 'requests', 'one', id] as const,
  route: (orgId: string, borrower: string, format: string, lenders: IllLenderIn[]) =>
    [...illKeys.all(orgId), 'route', borrower, format, lenders] as const,
  preferences: (orgId: string, library: string) => [...illKeys.all(orgId), 'preferences', library] as const,
  settings: (orgId: string) => [...illKeys.all(orgId), 'settings'] as const,
};

export function getIllRequests(orgId: string, query: IllListQuery) {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== '') params.set(k, String(v));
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

export const changeIllSettings = (orgId: string, fields: Partial<IllSettings>) =>
  apiFetch<IllSettings>(`${base(orgId)}/settings`, { method: 'PATCH', body: JSON.stringify(fields) });
