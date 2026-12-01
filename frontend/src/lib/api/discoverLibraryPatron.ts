/**
 * Library patrons in the public catalog: sign-in by emailed link, and
 * requesting copies to use in the reading room.
 *
 * Backend: routers/discover_library_patron.py. The patron session is an
 * HttpOnly cookie the browser sends only to /api/discover/{slug}/library/patron,
 * so nothing here handles a token. State-changing calls carry the CSRF header
 * through apiFetch.
 */
import { z } from 'zod';
import { apiFetch, ApiError, validate } from './_utils';

const PatronSchema = z.object({
  display_name: z.string(),
  card_number: z.string().nullable(),
  registration_current: z.boolean(),
  registration_ends: z.string().nullable(),
  blocked: z.boolean(),
  blocked_until: z.string().nullable(),
  /** What the library tells the patron about a block. */
  block_message: z.string().nullable(),
});
export type LibraryPatronIdentity = z.infer<typeof PatronSchema>;

const ClosedSchema = z.object({
  /** ISO weekday numbers, Monday 1 to Sunday 7. */
  weekdays: z.array(z.number().int()),
  /** Closures in the coming months, by their next dates. */
  closures: z.array(z.object({ name: z.string(), starts_on: z.string(), ends_on: z.string() })),
});
/** When the library is closed, so a patron doesn't ask for those days. */
export type LibraryClosedDays = z.infer<typeof ClosedSchema>;
export const NO_CLOSED_DAYS: LibraryClosedDays = { weekdays: [], closures: [] };

const SessionSchema = z.object({
  enabled: z.boolean(),
  note: z.string().nullable(),
  closed: ClosedSchema.optional(),
  patron: PatronSchema.nullable(),
});
export interface LibraryPatronSessionState {
  /** False when the library doesn't take requests from the catalog (API 404). */
  enabled: boolean;
  /** What the library tells patrons when they request. */
  note: string | null;
  closed: LibraryClosedDays;
  patron: LibraryPatronIdentity | null;
}

const RequestSchema = z.object({
  request_id: z.string(),
  status: z.enum(['pending', 'on_hold', 'in_use', 'completed', 'cancelled']),
  status_label: z.string(),
  title: z.string().nullable(),
  /** Null once the record is no longer in the public catalog. */
  bib_record_id: z.string().nullable(),
  copy: z.string().nullable(),
  needed_on: z.string().nullable(),
  notes: z.string().nullable(),
  requested_at: z.string().nullable(),
  closed_at: z.string().nullable(),
  can_cancel: z.boolean(),
});
export type MyLibraryRequest = z.infer<typeof RequestSchema>;

const MyRequestsSchema = z.object({
  patron: PatronSchema,
  open: z.array(RequestSchema),
  closed: z.array(RequestSchema),
});
export type MyLibraryRequests = z.infer<typeof MyRequestsSchema>;

const base = (orgSlug: string) => `/discover/${encodeURIComponent(orgSlug)}/library/patron`;

export const OFF_SESSION: LibraryPatronSessionState = { enabled: false, note: null, closed: NO_CLOSED_DAYS, patron: null };

export async function getLibraryPatronSession(orgSlug: string): Promise<LibraryPatronSessionState> {
  try {
    const session = validate(SessionSchema, await apiFetch(`${base(orgSlug)}/session`, { skipAuth: true }));
    return { ...session, closed: session.closed ?? NO_CLOSED_DAYS };
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return OFF_SESSION;
    throw err;
  }
}

export async function requestLibraryPatronSignInLink(orgSlug: string, email: string): Promise<string> {
  const data = await apiFetch<{ message: string }>(`${base(orgSlug)}/sign-in/request`, {
    method: 'POST', body: JSON.stringify({ email }), skipAuth: true,
  });
  return data.message;
}

export async function exchangeLibraryPatronSignInLink(orgSlug: string, token: string): Promise<LibraryPatronIdentity> {
  const data = await apiFetch(`${base(orgSlug)}/sign-in/exchange`, {
    method: 'POST', body: JSON.stringify({ token }), skipAuth: true,
  });
  return validate(z.object({ patron: PatronSchema }), data).patron;
}

export async function libraryPatronSignOut(orgSlug: string): Promise<void> {
  await apiFetch(`${base(orgSlug)}/sign-out`, { method: 'POST', skipAuth: true });
}

export async function getMyLibraryRequests(orgSlug: string): Promise<MyLibraryRequests> {
  return validate(MyRequestsSchema, await apiFetch(`${base(orgSlug)}/requests`, { skipAuth: true }));
}

export async function placeMyLibraryRequest(
  orgSlug: string,
  body: { item_id: string; needed_on?: string | null; notes?: string | null },
): Promise<MyLibraryRequest> {
  const data = await apiFetch(`${base(orgSlug)}/requests`, { method: 'POST', body: JSON.stringify(body), skipAuth: true });
  return validate(RequestSchema, data);
}

export async function cancelMyLibraryRequest(orgSlug: string, requestId: string): Promise<MyLibraryRequest> {
  const data = await apiFetch(`${base(orgSlug)}/requests/${encodeURIComponent(requestId)}/cancel`, {
    method: 'POST', skipAuth: true,
  });
  return validate(RequestSchema, data);
}
