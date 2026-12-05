/**
 * Staff single sign-on: signing in to Madrona with the organization's own
 * OpenID Connect service, and the organization's settings for it.
 * Backend: routers/auth_sso.py, routers/organization_sso.py,
 * services/staff_sso.py.
 */
import { API_BASE_URL, apiFetch } from '../apiClient';

export interface SsoHint {
  org_slug: string;
  label: string;
  /** Staff with this email must use it: a password won't do. */
  required: boolean;
}

/** Which single sign-on an email uses, if any. */
export async function discoverSso(email: string): Promise<SsoHint | null> {
  const res = await apiFetch<{ sso: SsoHint | null }>('/auth/sso/discover', {
    method: 'POST',
    body: JSON.stringify({ email }),
  });
  return res.sso ?? null;
}

/** Where to send the browser to sign in with the service (a full page
 *  load, not a fetch: the service's pages come next). ``reauth``: signed in
 *  already, signing in again so sensitive actions are open again. */
export function ssoStartUrl(orgSlug: string, opts: { returnTo?: string; reauth?: boolean } = {}): string {
  const params = new URLSearchParams();
  if (opts.returnTo && opts.returnTo !== '/') params.set('return', opts.returnTo);
  if (opts.reauth) params.set('reauth', '1');
  const query = params.toString();
  return `${API_BASE_URL}/auth/sso/${encodeURIComponent(orgSlug)}/start${query ? `?${query}` : ''}`;
}

/** What to tell someone the service sent back without signing them in
 *  (``?sso_error=`` on the sign-in page). */
export const SSO_ERRORS: Record<string, string> = {
  unavailable: 'Single sign-on isn’t available for this organization just now. Try again, or ask an administrator.',
  expired: 'That sign-in took too long or was started in another window. Please try again.',
  refused: 'The sign-in service’s answer couldn’t be accepted, so you weren’t signed in. Please try again.',
  token_refused: 'The sign-in service didn’t accept Madrona’s request. Ask an administrator to check the single sign-on settings.',
  cancelled: 'Signing in was cancelled.',
  not_invited: 'Your account at the sign-in service isn’t one Madrona knows. Ask an administrator to invite you.',
  linked_elsewhere: 'Your Madrona account is already linked to a different account at the sign-in service. Ask an administrator.',
  inactive: 'Your Madrona account isn’t active. Ask an administrator.',
  other_person: 'You signed in again as someone else, so nothing changed. Sign in again as yourself.',
  password_only: 'Platform administrators sign in with their password and verification code, not single sign-on.',
  busy: 'Too many sign-in attempts just now. Please wait a minute and try again.',
};

export function ssoErrorMessage(code: string): string {
  return SSO_ERRORS[code] ?? 'Signing in with single sign-on didn’t work. Please try again.';
}

// ── The organization's settings ───────────────────────────────────────────

export interface SsoDomain {
  domain_id: string;
  domain: string;
  verified_at: string | null;
  verified_how: 'dns' | 'platform_admin' | null;
  txt_name: string;
  txt_value: string;
}

export interface SsoPerson {
  user_id: string | null;
  email: string | null;
  name: string | null;
}

export interface SsoConfig {
  provider: string;
  enabled: boolean;
  label: string | null;
  issuer: string | null;
  client_id: string | null;
  has_client_secret: boolean;
  auto_provision_users: boolean;
  require_sso: boolean;
  break_glass_user_id: string | null;
}

export interface SsoSettings {
  redirect_uri: string;
  config: SsoConfig | null;
  domains: SsoDomain[];
  waiting: number;
  members: SsoPerson[];
  sessions_ended?: number;
}

export interface SsoSettingsBody {
  enabled: boolean;
  label: string | null;
  issuer: string | null;
  client_id: string | null;
  /** Left out: kept. "": removed. */
  client_secret?: string;
  auto_provision_users: boolean;
  require_sso: boolean;
  break_glass_user_id: string | null;
}

export interface SsoRequest extends SsoPerson {
  request_id: string;
  requested_at: string;
}

export interface SsoIdentity extends SsoPerson {
  identity_id: string;
  linked_at: string;
  last_used_at: string | null;
}

const base = (orgId: string) => `/organizations/${orgId}/sso`;

export const ssoSettingsQueryKey = (orgId: string) => ['staff-sso', orgId] as const;
export const ssoRequestsQueryKey = (orgId: string) => ['staff-sso', orgId, 'requests'] as const;
export const ssoIdentitiesQueryKey = (orgId: string) => ['staff-sso', orgId, 'identities'] as const;

export const getSsoSettings = (orgId: string) => apiFetch<SsoSettings>(base(orgId));

export const saveSsoSettings = (orgId: string, body: SsoSettingsBody) =>
  apiFetch<SsoSettings>(base(orgId), { method: 'PUT', body: JSON.stringify(body) });

export const checkSsoService = (orgId: string, issuer: string) =>
  apiFetch<{ ok: boolean; message: string }>(`${base(orgId)}/check`, {
    method: 'POST',
    body: JSON.stringify({ issuer }),
  });

export const addSsoDomain = (orgId: string, domain: string) =>
  apiFetch<SsoDomain>(`${base(orgId)}/domains`, { method: 'POST', body: JSON.stringify({ domain }) });

export const verifySsoDomain = (orgId: string, domainId: string) =>
  apiFetch<SsoDomain & { sessions_ended: number }>(`${base(orgId)}/domains/${domainId}/verify`, { method: 'POST' });

export const removeSsoDomain = (orgId: string, domainId: string) =>
  apiFetch<{ deleted: boolean }>(`${base(orgId)}/domains/${domainId}`, { method: 'DELETE' });

export const getSsoRequests = (orgId: string) =>
  apiFetch<{ requests: SsoRequest[]; roles: { role_id: string; display_name: string }[] }>(`${base(orgId)}/requests`);

export const approveSsoRequest = (orgId: string, requestId: string, roleId: string) =>
  apiFetch<{ approved: boolean }>(`${base(orgId)}/requests/${requestId}/approve`, {
    method: 'POST',
    body: JSON.stringify({ role_id: roleId }),
  });

export const declineSsoRequest = (orgId: string, requestId: string) =>
  apiFetch<{ declined: boolean }>(`${base(orgId)}/requests/${requestId}/decline`, { method: 'POST' });

export const getSsoIdentities = (orgId: string) =>
  apiFetch<{ identities: SsoIdentity[] }>(`${base(orgId)}/identities`);

export const unlinkSsoIdentity = (orgId: string, identityId: string) =>
  apiFetch<{ unlinked: boolean; sessions_ended: number }>(`${base(orgId)}/identities/${identityId}`, {
    method: 'DELETE',
  });
