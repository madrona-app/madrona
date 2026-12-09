/**
 * Interlibrary loan: the pages for readers. Anyone can search and ask; a
 * request is seen by its key, from the link in an email, or by whoever is
 * signed in with the card it was asked for with. Who is signed in is in a
 * cookie only the server reads.
 * Backend: routers/ill_readers.py.
 */
import { ApiError, apiFetch } from '../apiClient';
import type { IllLenderIn, IllStatus } from './illRequests';

const base = (slug: string) => `/borrow/${encodeURIComponent(slug)}`;

export interface ReaderLibrary {
  library_id: string;
  name: string;
  city: string | null;
  state: string | null;
  phone: string | null;
  email: string | null;
  website: string | null;
  closed_until: string | null;
  /** Whether its readers can ask for things here. */
  requests: boolean;
  /** Whether its system checks their cards: then they give their PIN, and can sign in. */
  checks_cards: boolean;
}

export interface ReaderPages {
  name: string;
  note: string | null;
  libraries: ReaderLibrary[];
  /** The organization's own library has a public catalog, at /c/:orgSlug/library. */
  library_catalog?: boolean;
}

export interface Reader {
  library_id: string;
  library: string;
  card: string;
  name: string | null;
  email: string | null;
  phone: string | null;
}

export interface ReaderSession { reader: Reader | null }

export interface ReaderRequest {
  request_id: string;
  number: number;
  status: IllStatus;
  title: string;
  author: string | null;
  format_label: string;
  year: number | null;
  /** The reader's own. */
  library: ReaderLibrary;
  /** The library it comes from, once one has said yes. */
  lender: string | null;
  needed_by: string | null;
  due_on: string | null;
  overdue: boolean;
  collected: boolean;
  renewal: 'asked' | 'yes' | 'no' | null;
  asked_at: string;
  closed_at: string | null;
  may: ('cancel' | 'renew')[];
}

export interface ReaderRequestDraft {
  library_id: string;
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
  card?: string | null;
  pin?: string | null;
  name?: string | null;
  email: string | null;
  phone: string | null;
  needed_by: string | null;
  note: string | null;
}

export interface ReaderPlaced {
  request: ReaderRequest;
  /** What opens it, for whoever asked. */
  key: string;
  emailed: boolean;
}

export const readerKeys = {
  pages: (slug: string) => ['borrow', slug] as const,
  session: (slug: string) => ['borrow', slug, 'session'] as const,
  mine: (slug: string) => ['borrow', slug, 'mine'] as const,
  requests: (slug: string) => ['borrow', slug, 'requests'] as const,
  request: (slug: string, id: string, key: string) => ['borrow', slug, 'requests', id, key] as const,
};

export const readerSearchAt = (slug: string) => `${base(slug)}/search`;

export const getReaderPages = (slug: string) => apiFetch<ReaderPages>(base(slug));

export const getReaderSession = (slug: string) => apiFetch<ReaderSession>(`${base(slug)}/session`);

export const readerSignIn = (slug: string, libraryId: string, card: string, pin: string) =>
  apiFetch<ReaderSession>(`${base(slug)}/session`, {
    method: 'POST',
    body: JSON.stringify({ library_id: libraryId, card, pin }),
  });

export const readerSignOut = (slug: string) => apiFetch<ReaderSession>(`${base(slug)}/session`, { method: 'DELETE' });

export const emailReaderLinks = (slug: string, email: string) =>
  apiFetch<{ message: string }>(`${base(slug)}/links`, { method: 'POST', body: JSON.stringify({ email }) });

export const placeReaderRequest = (slug: string, draft: ReaderRequestDraft) =>
  apiFetch<ReaderPlaced>(`${base(slug)}/requests`, { method: 'POST', body: JSON.stringify(draft) });

export const getMyReaderRequests = (slug: string) => apiFetch<{ items: ReaderRequest[] }>(`${base(slug)}/mine`);

const withKey = (key: string) => (key ? { headers: { 'X-Request-Key': key } } : {});

export const getReaderRequest = (slug: string, id: string, key: string) =>
  apiFetch<ReaderRequest>(`${base(slug)}/requests/${id}`, withKey(key));

export const doToReaderRequest = (slug: string, id: string, key: string, action: 'cancel' | 'renew') =>
  apiFetch<ReaderRequest>(`${base(slug)}/requests/${id}/${action}`, { method: 'POST', ...withKey(key) });

/** What went wrong, for a reader: what the server says, which is meant for them. */
export function readerMessage(error: unknown): string {
  const meant = error instanceof ApiError && (error.status < 500 || error.status === 503)
    && error.message && !error.message.startsWith('Request failed');
  return meant ? (error as ApiError).message : 'That didn’t work. Check what you typed, or try again in a moment.';
}
