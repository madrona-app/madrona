/**
 * The anonymous gallery-guide visitor: a random id kept in this browser, one
 * per museum, and the visitor routes that use it.
 *
 * The id is the visitor's only identity. It goes in request bodies, never in
 * URLs. Erasing forgets it here as well as on the server.
 */

import type { VisitorInterest } from './visitorInterests';

// Same-origin by default, matching lib/apiClient.ts.
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '/api';

/** The guide's visitor routes are at /api/guide/…, so strip the /api suffix. */
export function guideApiBase(): string {
  return API_BASE_URL.replace(/\/api\/?$/, '');
}

export function visitorSessionKey(orgSlug: string) { return `madrona-visitor-session:${orgSlug}`; }
export function visitorConversationKey(orgSlug: string) { return `madrona-visitor-conv:${orgSlug}`; }
/** The object this tab's conversation started on, if any. */
export function visitorConversationAboutKey(orgSlug: string) { return `madrona-visitor-about:${orgSlug}`; }
export function visitorMessagesKey(orgSlug: string) { return `madrona-visitor-messages:${orgSlug}`; }
/** Whether the visitor answered the summary offer this tab session. */
export function summaryOfferKey(orgSlug: string) { return `madrona-visit-summary-offer:${orgSlug}`; }
function objectLoggedKey(orgSlug: string, objectId: string) { return `madrona-object-logged:${orgSlug}:${objectId}`; }

export function getOrCreateVisitorSessionId(orgSlug: string): string {
  const key = visitorSessionKey(orgSlug);
  let id = localStorage.getItem(key);
  if (!id) {
    id = crypto.randomUUID();
    localStorage.setItem(key, id);
  }
  return id;
}

/** Use the id the server settled on (its cookie wins over this browser's storage). */
export function adoptVisitorSessionId(orgSlug: string, id: string): void {
  localStorage.setItem(visitorSessionKey(orgSlug), id);
}

/** Forget this museum's visitor in this browser: the id, the chat, what was logged. */
export function forgetVisitor(orgSlug: string): void {
  localStorage.removeItem(visitorSessionKey(orgSlug));
  const prefix = `madrona-object-logged:${orgSlug}:`;
  const tabKeys = [
    visitorConversationKey(orgSlug), visitorConversationAboutKey(orgSlug),
    visitorMessagesKey(orgSlug), summaryOfferKey(orgSlug),
  ];
  for (let i = sessionStorage.length - 1; i >= 0; i--) {
    const key = sessionStorage.key(i);
    if (key && (key.startsWith(prefix) || tabKeys.includes(key))) sessionStorage.removeItem(key);
  }
}

export class GuideRequestError extends Error {
  readonly status: number;

  constructor(status: number) {
    super(`Guide request failed: ${status}`);
    this.status = status;
  }
}

async function send(orgSlug: string, path: string, body: unknown, method = 'POST'): Promise<unknown> {
  const res = await fetch(`${guideApiBase()}/api/guide/${encodeURIComponent(orgSlug)}/${path}`, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new GuideRequestError(res.status);
  return res.json().catch(() => null);
}

/**
 * Note that the visitor looked at an object, once per object per tab session.
 * A QR scan says they were standing in front of it.
 */
export function recordObjectLooked(orgSlug: string, objectId: string, how: 'qr_scan' | 'object_view'): void {
  const guard = objectLoggedKey(orgSlug, objectId);
  if (sessionStorage.getItem(guard)) return;
  sessionStorage.setItem(guard, '1');
  send(orgSlug, 'visitor/interaction', {
    session_id: getOrCreateVisitorSessionId(orgSlug),
    interaction_type: how,
    entity_type: 'collection_object',
    entity_id: objectId,
    ...(how === 'qr_scan' ? { source: 'qr_scan' } : {}),
  }).catch(() => { /* a missed record costs one line of a summary */ });
}

/** Ask for a summary of this visit; optionally, to be kept posted. */
export async function askForVisitSummary(orgSlug: string, email: string, keepPosted: boolean): Promise<void> {
  await send(orgSlug, 'visitor/visit-summary', {
    session_id: getOrCreateVisitorSessionId(orgSlug),
    email,
    keep_posted: keepPosted,
  });
}

/** Erase everything the museum keeps about this browser's visitor. */
export async function eraseVisitorData(orgSlug: string): Promise<void> {
  const id = localStorage.getItem(visitorSessionKey(orgSlug));
  if (id) await send(orgSlug, 'visitor-data', { session_id: id }, 'DELETE');
  forgetVisitor(orgSlug);
}

/** How a visitor says who they are: the link in a summary email, which works on
 * any device, or the session kept in this browser. */
export type VisitorSelf = { visitorId: string; key: string } | { sessionId: string };

function selfBody(self: VisitorSelf) {
  return 'key' in self ? { visitor_id: self.visitorId, key: self.key } : { session_id: self.sessionId };
}

/** The visitor this browser knows at this museum, without creating one. */
export function visitorInThisBrowser(orgSlug: string): VisitorSelf | null {
  const sessionId = localStorage.getItem(visitorSessionKey(orgSlug));
  return sessionId ? { sessionId } : null;
}

/** What the museum keeps: the same interests its staff would see. */
export interface VisitorOwnData {
  kept: boolean;
  keep_posted: boolean;
  visit_count: number;
  history_months: number;
  interests: VisitorInterest[];
}

export async function readOwnData(orgSlug: string, self: VisitorSelf): Promise<VisitorOwnData> {
  return await send(orgSlug, 'visitor/own-data', selfBody(self)) as VisitorOwnData;
}

export async function stopEmails(orgSlug: string, self: VisitorSelf): Promise<void> {
  await send(orgSlug, 'visitor/stop-emails', selfBody(self));
}

/** From the link in a summary email. */
export async function eraseByLink(orgSlug: string, visitorId: string, key: string): Promise<void> {
  await send(orgSlug, 'visitor/erase', { visitor_id: visitorId, key });
}
