/**
 * Library patrons in the public catalog: sign-in by emailed link or with a
 * card number and PIN, and choosing a PIN; what they
 * have on loan, renewing it; their holds, placing and cancelling them; and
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
  /** They have a PIN (never the PIN itself). */
  has_pin: z.boolean().default(false),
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

const FeaturesSchema = z.object({
  /** Sign in with a card number and PIN, and choose a PIN. */
  pins: z.boolean().default(false),
  renewals: z.boolean(),
  holds: z.boolean(),
  requests: z.boolean(),
});
/** What signed-in patrons may do in the catalog, as the library allows. */
export type LibraryPatronFeatures = z.infer<typeof FeaturesSchema>;
export const NO_FEATURES: LibraryPatronFeatures = { pins: false, renewals: false, holds: false, requests: false };

const SessionSchema = z.object({
  enabled: z.boolean(),
  features: FeaturesSchema.optional(),
  note: z.string().nullable(),
  closed: ClosedSchema.optional(),
  patron: PatronSchema.nullable(),
  signed_in_with: z.enum(['link', 'pin', 'oidc']).nullable().optional(),
  sign_in_service: z.object({ label: z.string(), linked: z.boolean() }).nullable().optional(),
});
/** How a patron signed in: an emailed link, their card number and PIN, or the library's sign-in service. */
export type LibraryPatronSignedInWith = 'link' | 'pin' | 'oidc';
/** The library's outside sign-in service, when it has one on: its name, and whether my account there is linked. */
export interface LibrarySignInService { label: string; linked: boolean }
export interface LibraryPatronSessionState {
  /** False when the library doesn't let patrons sign in to the catalog (API 404). */
  enabled: boolean;
  features: LibraryPatronFeatures;
  /** What the library tells patrons when they request. */
  note: string | null;
  closed: LibraryClosedDays;
  patron: LibraryPatronIdentity | null;
  signed_in_with?: LibraryPatronSignedInWith | null;
  sign_in_service?: LibrarySignInService | null;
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

const LoanSchema = z.object({
  loan_id: z.string(),
  title: z.string().nullable(),
  /** Null once the record is no longer in the public catalog. */
  bib_record_id: z.string().nullable(),
  copy: z.string().nullable(),
  loaned_at: z.string(),
  due_at: z.string(),
  /** The day it is due, in the library's own time. */
  due_on: z.string(),
  /** "15:00" for a loan counted in hours; null when due at the day's close. */
  due_time: z.string().nullable(),
  overdue: z.boolean(),
  /** The day it will be counted as lost if it isn't back, when the library
   * counts loans as lost after a time. */
  lost_on: z.string().nullable().default(null),
  renewals: z.number().int(),
  can_renew: z.boolean(),
  /** Why it can't be renewed, when renewing is on and it can't. */
  renew_problem: z.string().nullable(),
});
export type MyLibraryLoan = z.infer<typeof LoanSchema>;

const MyLoansSchema = z.object({
  patron: PatronSchema,
  /** Why no loan can be renewed now (their registration, a block). */
  cannot_renew: z.string().nullable(),
  loans: z.array(LoanSchema),
});
export type MyLibraryLoans = z.infer<typeof MyLoansSchema>;

const ChargeSchema = z.object({
  charge_id: z.string(),
  kind: z.enum(['overdue', 'lost', 'lost_processing', 'manual']),
  /** "Overdue fine", "Lost copy", "Processing fee", "Charge". */
  label: z.string(),
  /** "5 days overdue", or what the library charged for. */
  description: z.string().nullable(),
  title: z.string().nullable(),
  copy: z.string().nullable(),
  charged_on: z.string(),
  /** Money as text, to the cent. */
  amount: z.string(),
  outstanding: z.string(),
});
export type MyLibraryCharge = z.infer<typeof ChargeSchema>;

const MyChargesSchema = z.object({
  currency: z.string(),
  balance: z.string(),
  /** Owing this or more stops renewing and holds; null: no limit. */
  limit: z.string().nullable(),
  /** What the library owes the patron back (a lost item that came back). */
  refund_due: z.string().default('0.00'),
  charges: z.array(ChargeSchema),
});
export type MyLibraryCharges = z.infer<typeof MyChargesSchema>;

const HoldSchema = z.object({
  hold_id: z.string(),
  status: z.enum(['waiting', 'ready', 'fulfilled', 'cancelled', 'expired']),
  status_label: z.string(),
  title: z.string().nullable(),
  bib_record_id: z.string().nullable(),
  item_level: z.boolean(),
  /** The copy a hold on one copy is for, or the one put aside. */
  copy: z.string().nullable(),
  /** Place among the title's waiting holds, first 1. */
  queue_position: z.number().int().nullable(),
  /** Waiting, but not to be put aside for them until after suspended_until. */
  suspended: z.boolean(),
  suspended_until: z.string().nullable(),
  expires_on: z.string().nullable(),
  placed_at: z.string(),
  /** Ready: the last day to collect it. */
  pickup_by: z.string().nullable(),
  closed_at: z.string().nullable(),
  can_cancel: z.boolean(),
});
export type MyLibraryHold = z.infer<typeof HoldSchema>;

const MyHoldsSchema = z.object({
  patron: PatronSchema,
  /** Why the patron can't place holds now. */
  cannot_hold: z.string().nullable(),
  /** Days the library is open that a copy waits on the hold shelf. */
  pickup_days: z.number().int(),
  open: z.array(HoldSchema),
  /** Closed in the last 30 days. */
  closed: z.array(HoldSchema),
});
export type MyLibraryHolds = z.infer<typeof MyHoldsSchema>;

const base = (orgSlug: string) => `/discover/${encodeURIComponent(orgSlug)}/library/patron`;

export const OFF_SESSION: LibraryPatronSessionState = {
  enabled: false, features: NO_FEATURES, note: null, closed: NO_CLOSED_DAYS, patron: null,
};

export async function getLibraryPatronSession(orgSlug: string): Promise<LibraryPatronSessionState> {
  try {
    const session = validate(SessionSchema, await apiFetch(`${base(orgSlug)}/session`, { skipAuth: true }));
    return { ...session, features: session.features ?? NO_FEATURES, closed: session.closed ?? NO_CLOSED_DAYS };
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

/** Sign in with a card number and PIN (where the library allows it). */
export async function signInWithLibraryPatronPin(orgSlug: string, cardNumber: string, pin: string): Promise<LibraryPatronIdentity> {
  const data = await apiFetch(`${base(orgSlug)}/sign-in/pin`, {
    method: 'POST', body: JSON.stringify({ card_number: cardNumber, pin }), skipAuth: true,
  });
  return validate(z.object({ patron: PatronSchema }), data).patron;
}

/** Choose my PIN. The current one is needed when signed in with a PIN. */
export async function chooseMyLibraryPatronPin(
  orgSlug: string, newPin: string, currentPin?: string | null,
): Promise<LibraryPatronIdentity> {
  const data = await apiFetch(`${base(orgSlug)}/pin`, {
    method: 'PUT', body: JSON.stringify({ new_pin: newPin, current_pin: currentPin || null }), skipAuth: true,
  });
  return validate(z.object({ patron: PatronSchema }), data).patron;
}

/** Sign out. After signing in with the library's sign-in service, where to go to be signed out of it too. */
export async function libraryPatronSignOut(orgSlug: string): Promise<string | null> {
  const data = await apiFetch<{ logout_url?: string | null } | undefined>(`${base(orgSlug)}/sign-out`, {
    method: 'POST', skipAuth: true,
  });
  return data?.logout_url ?? null;
}

/** Where the browser goes to sign in with the library's sign-in service, or (signed in) to link my account there. */
export function signInServiceUrl(orgSlug: string, link = false): string {
  return `/api/discover/${encodeURIComponent(orgSlug)}/library/patron/oidc/start${link ? '?link=1' : ''}`;
}

/** Unlink my account at the library's sign-in service. */
export async function unlinkMySignInService(orgSlug: string): Promise<void> {
  await apiFetch(`${base(orgSlug)}/oidc/identity`, { method: 'DELETE', skipAuth: true });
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

export async function getMyLibraryLoans(orgSlug: string): Promise<MyLibraryLoans> {
  return validate(MyLoansSchema, await apiFetch(`${base(orgSlug)}/loans`, { skipAuth: true }));
}

/** What I owe the library: charges with something still owed. Paid at the library. */
export async function getMyLibraryCharges(orgSlug: string): Promise<MyLibraryCharges> {
  return validate(MyChargesSchema, await apiFetch(`${base(orgSlug)}/charges`, { skipAuth: true }));
}

export async function renewMyLibraryLoan(orgSlug: string, loanId: string): Promise<MyLibraryLoan> {
  const data = await apiFetch(`${base(orgSlug)}/loans/${encodeURIComponent(loanId)}/renew`, {
    method: 'POST', skipAuth: true,
  });
  return validate(LoanSchema, data);
}

export async function getMyLibraryHolds(orgSlug: string): Promise<MyLibraryHolds> {
  return validate(MyHoldsSchema, await apiFetch(`${base(orgSlug)}/holds`, { skipAuth: true }));
}

export async function placeMyLibraryHold(
  orgSlug: string,
  body: { bib_record_id: string; item_id?: string | null; expires_on?: string | null },
): Promise<MyLibraryHold> {
  const data = await apiFetch(`${base(orgSlug)}/holds`, { method: 'POST', body: JSON.stringify(body), skipAuth: true });
  return validate(HoldSchema, data);
}

export async function cancelMyLibraryHold(orgSlug: string, holdId: string): Promise<MyLibraryHold> {
  const data = await apiFetch(`${base(orgSlug)}/holds/${encodeURIComponent(holdId)}/cancel`, {
    method: 'POST', skipAuth: true,
  });
  return validate(HoldSchema, data);
}
