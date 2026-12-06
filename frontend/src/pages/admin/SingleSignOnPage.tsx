/**
 * SingleSignOnPage — the organization's own administrators set up staff
 * single sign-on with their OpenID Connect service: the service, the email
 * domains the organization shows are its own (by a DNS TXT record), the
 * people waiting for access after signing in with it, and who is linked to
 * an account there. Backend: routers/organization_sso.py,
 * services/staff_sso.py.
 */
import { useContext, useId, useState, type FormEvent } from 'react';
import { useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { KeyRound } from 'lucide-react';
import { useAuth } from '../../hooks/useAuth';
import { getFriendlyErrorMessage, ApiError } from '../../lib/apiClient';
import MfaChallengeContext from '../../contexts/MfaChallengeContext';
import { formatDateShort } from '@/lib/formatters';
import {
  addSsoDomain,
  approveSsoRequest,
  checkSsoService,
  declineSsoRequest,
  getSsoIdentities,
  getSsoRequests,
  getSsoSettings,
  removeSsoDomain,
  saveSsoSettings,
  ssoIdentitiesQueryKey,
  ssoRequestsQueryKey,
  ssoSettingsQueryKey,
  unlinkSsoIdentity,
  verifySsoDomain,
  type SsoDomain,
  type SsoSettings,
  type SsoSettingsBody,
} from '../../lib/api/staffSso';

const focusRing = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass = `w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink ${focusRing} focus-visible:border-bark`;
const secondaryButton = `px-3 py-2 min-h-[44px] border border-lichen rounded-lg text-sm text-ink bg-parchment hover:bg-stone/30 ${focusRing}`;

/** Sensitive changes need a recent check; with the app's prompt for one
 *  when it's there. */
function useGuarded() {
  const mfa = useContext(MfaChallengeContext);
  return <T,>(fn: () => Promise<T>) => (mfa ? mfa.withMfaChallenge(fn) : fn());
}

function person(p: { name: string | null; email: string | null }) {
  return p.name && p.name !== p.email ? `${p.name} (${p.email})` : p.email ?? 'Someone';
}

export default function SingleSignOnPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const { user } = useAuth();
  const permissions = user?.permissions ?? [];
  const canManage = permissions.includes('org.manage_settings') || permissions.includes('platform.admin');
  const canAddPeople = permissions.includes('org.users.create') || permissions.includes('platform.admin');
  const settings = useQuery({ queryKey: ssoSettingsQueryKey(orgId), queryFn: () => getSsoSettings(orgId), enabled: !!orgId });

  return (
    <div className="max-w-4xl mx-auto py-8 px-6 space-y-8">
      <div className="flex items-center gap-3">
        <div className="p-2 bg-bark/10 rounded-lg">
          <KeyRound size={24} className="text-bark" aria-hidden="true" />
        </div>
        <div>
          <h1 className="text-2xl font-semibold text-ink">Single sign-on</h1>
          <p className="text-sm text-archive">
            Staff sign in to Madrona with your organization&rsquo;s own sign-in service (OpenID Connect).
          </p>
        </div>
      </div>

      {settings.isLoading && <p className="text-sm text-archive">Loading…</p>}
      {settings.isError && (
        <p role="alert" className="text-sm text-semantic-error">
          {settings.error instanceof ApiError && settings.error.status === 403
            ? 'Single sign-on is set up by people who manage the organization’s settings.'
            : getFriendlyErrorMessage(settings.error)}
        </p>
      )}
      {settings.data && (
        <>
          <ServiceSection orgId={orgId} saved={settings.data} canManage={canManage} />
          <DomainsSection orgId={orgId} domains={settings.data.domains} canManage={canManage} />
          <RequestsSection orgId={orgId} canDecide={canAddPeople} waiting={settings.data.waiting} />
          <LinksSection orgId={orgId} canManage={canManage} />
        </>
      )}
    </div>
  );
}

function ServiceSection({ orgId, saved, canManage }: { orgId: string; saved: SsoSettings; canManage: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const guarded = useGuarded();
  const config = saved.config;
  const [enabled, setEnabled] = useState(!!config?.enabled);
  const [label, setLabel] = useState(config?.label ?? '');
  const [issuer, setIssuer] = useState(config?.issuer ?? '');
  const [clientId, setClientId] = useState(config?.client_id ?? '');
  const [secret, setSecret] = useState('');
  const [removeSecret, setRemoveSecret] = useState(false);
  const [newPeople, setNewPeople] = useState(!!config?.auto_provision_users);
  const [required, setRequired] = useState(!!config?.require_sso);
  const [breakGlass, setBreakGlass] = useState(config?.break_glass_user_id ?? '');
  const [problem, setProblem] = useState('');
  const [status, setStatus] = useState('');
  const [checkResult, setCheckResult] = useState<{ ok: boolean; message: string } | null>(null);

  const save = useMutation({
    mutationFn: (body: SsoSettingsBody) => guarded(() => saveSsoSettings(orgId, body)),
    onSuccess: (next) => {
      queryClient.setQueryData(ssoSettingsQueryKey(orgId), next);
      setSecret('');
      setRemoveSecret(false);
      setProblem('');
      const ended = next.sessions_ended ? ` ${next.sessions_ended} password session${next.sessions_ended === 1 ? '' : 's'} ended.` : '';
      setStatus(next.config?.enabled ? `Saved. Staff can sign in with ${next.config.label}.${ended}` : 'Saved. Single sign-on is off.');
    },
    onError: (err) => { setStatus(''); setProblem(getFriendlyErrorMessage(err)); },
  });
  const check = useMutation({
    mutationFn: () => checkSsoService(orgId, issuer.trim()),
    onSuccess: setCheckResult,
    onError: (err) => setCheckResult({ ok: false, message: getFriendlyErrorMessage(err) }),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (save.isPending) return;
    setStatus('');
    if (enabled && (!label.trim() || !issuer.trim() || !clientId.trim())) {
      setProblem('Give the service’s name, its issuer address and the client ID before turning it on.');
      return;
    }
    if (required && !breakGlass) {
      setProblem('Choose who can always sign in with a password, in case the service is down.');
      return;
    }
    const body: SsoSettingsBody = {
      enabled,
      label: label.trim() || null,
      issuer: issuer.trim() || null,
      client_id: clientId.trim() || null,
      auto_provision_users: newPeople,
      require_sso: required,
      break_glass_user_id: breakGlass || null,
    };
    if (secret) body.client_secret = secret;
    else if (removeSecret) body.client_secret = '';
    setProblem('');
    save.mutate(body);
  };

  return (
    <section aria-labelledby={`${id}-h`} className="space-y-4">
      <h2 id={`${id}-h`} className="text-lg font-semibold text-ink">The sign-in service</h2>
      <form onSubmit={submit} noValidate className="space-y-4">
        <div className="flex items-center gap-2">
          <input type="checkbox" id={`${id}-on`} checked={enabled} disabled={!canManage} className="h-4 w-4"
            onChange={(e) => { setEnabled(e.target.checked); setStatus(''); }} />
          <label htmlFor={`${id}-on`} className="text-sm text-ink">Staff may sign in with it</label>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor={`${id}-label`} className="block text-sm font-medium text-ink mb-1">Name staff know it by</label>
            <input id={`${id}-label`} value={label} maxLength={60} readOnly={!canManage} className={fieldClass}
              onChange={(e) => setLabel(e.target.value)} />
          </div>
          <div>
            <label htmlFor={`${id}-issuer`} className="block text-sm font-medium text-ink mb-1">Its issuer address</label>
            <input id={`${id}-issuer`} value={issuer} maxLength={500} readOnly={!canManage} inputMode="url"
              aria-describedby={`${id}-issuer-hint`} className={fieldClass}
              onChange={(e) => { setIssuer(e.target.value); setCheckResult(null); }} />
            <p id={`${id}-issuer-hint`} className="text-xs text-archive mt-1">
              Starts with https://, like https://login.example.org/oauth2/default.
            </p>
            {canManage && (
              <button type="button" className={`${secondaryButton} mt-2`} disabled={!issuer.trim() || check.isPending}
                onClick={() => check.mutate()}>
                {check.isPending ? 'Checking…' : 'Check the service answers'}
              </button>
            )}
            <div role="status" aria-live="polite" className="text-sm mt-1">
              {checkResult && (
                <span className={checkResult.ok ? 'text-semantic-success' : 'text-semantic-error'}>{checkResult.message}</span>
              )}
            </div>
          </div>
          <div>
            <label htmlFor={`${id}-client`} className="block text-sm font-medium text-ink mb-1">Client ID</label>
            <input id={`${id}-client`} value={clientId} maxLength={255} readOnly={!canManage} className={fieldClass}
              onChange={(e) => setClientId(e.target.value)} />
          </div>
          <div>
            <label htmlFor={`${id}-secret`} className="block text-sm font-medium text-ink mb-1">Client secret (optional)</label>
            <input id={`${id}-secret`} type="password" value={secret} maxLength={2000} readOnly={!canManage} autoComplete="off"
              aria-describedby={`${id}-secret-hint`} className={fieldClass} onChange={(e) => setSecret(e.target.value)} />
            <p id={`${id}-secret-hint`} className="text-xs text-archive mt-1">
              {config?.has_client_secret ? 'One is kept, encrypted. Enter a new one to replace it.' : 'None kept.'}
            </p>
            {config?.has_client_secret && canManage && (
              <div className="flex items-center gap-2 mt-1">
                <input type="checkbox" id={`${id}-remove`} checked={removeSecret} className="h-4 w-4"
                  onChange={(e) => setRemoveSecret(e.target.checked)} />
                <label htmlFor={`${id}-remove`} className="text-sm text-ink">Remove the kept secret</label>
              </div>
            )}
          </div>
        </div>
        <p className="text-sm text-ink">
          Give the service this redirect address: <code className="break-all">{saved.redirect_uri}</code>
        </p>

        <fieldset className="space-y-3 border border-lichen rounded-lg p-4">
          <legend className="px-1 text-sm font-medium text-ink">Who comes in</legend>
          <p className="text-sm text-archive">
            The service signs in people already linked to it, and people whose verified email there is on one of the
            organization&rsquo;s domains below. Someone who isn&rsquo;t a member waits for an administrator to let
            them in, with a role.
          </p>
          <div className="flex items-start gap-2">
            <input type="checkbox" id={`${id}-new`} checked={newPeople} disabled={!canManage} className="h-4 w-4 mt-0.5"
              onChange={(e) => setNewPeople(e.target.checked)} />
            <label htmlFor={`${id}-new`} className="text-sm text-ink">
              People on the organization&rsquo;s domains who have no Madrona account yet may ask to join
            </label>
          </div>
          <div className="flex items-start gap-2">
            <input type="checkbox" id={`${id}-required`} checked={required} disabled={!canManage} className="h-4 w-4 mt-0.5"
              aria-describedby={`${id}-required-hint`} onChange={(e) => setRequired(e.target.checked)} />
            <div>
              <label htmlFor={`${id}-required`} className="text-sm text-ink">
                Staff on the organization&rsquo;s domains must use it
              </label>
              <p id={`${id}-required-hint`} className="text-xs text-archive">
                Their passwords stop working and their password sessions end. People with other email addresses keep
                their passwords.
              </p>
            </div>
          </div>
          {required && (
            <div>
              <label htmlFor={`${id}-glass`} className="block text-sm font-medium text-ink mb-1">
                Who can always sign in with a password
              </label>
              <select id={`${id}-glass`} value={breakGlass} disabled={!canManage} className={fieldClass}
                aria-describedby={`${id}-glass-hint`} onChange={(e) => setBreakGlass(e.target.value)}>
                <option value="">Choose a member…</option>
                {saved.members.map((m) => (
                  <option key={m.user_id} value={m.user_id ?? ''}>{person(m)}</option>
                ))}
              </select>
              <p id={`${id}-glass-hint`} className="text-xs text-archive mt-1">
                So an outage of the service can&rsquo;t lock everyone out.
              </p>
            </div>
          )}
        </fieldset>

        {problem && <p role="alert" className="text-sm text-semantic-error">{problem}</p>}
        {canManage ? (
          <button type="submit" aria-disabled={save.isPending || undefined} className={`btn-primary text-sm min-h-[44px] ${focusRing}`}>
            {save.isPending ? 'Saving…' : 'Save single sign-on'}
          </button>
        ) : (
          <p className="text-sm text-accessible-gray">Changing this requires permission to manage the organization&apos;s settings.</p>
        )}
        <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">{status}</div>
      </form>
    </section>
  );
}

function DomainsSection({ orgId, domains, canManage }: { orgId: string; domains: SsoDomain[]; canManage: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const guarded = useGuarded();
  const [domain, setDomain] = useState('');
  const [problem, setProblem] = useState('');
  const [status, setStatus] = useState('');
  const refresh = () => queryClient.invalidateQueries({ queryKey: ssoSettingsQueryKey(orgId) });

  const add = useMutation({
    mutationFn: () => guarded(() => addSsoDomain(orgId, domain.trim())),
    onSuccess: (d) => { setDomain(''); setProblem(''); setStatus(`Added ${d.domain}. Publish its TXT record, then check it.`); void refresh(); },
    onError: (err) => { setStatus(''); setProblem(getFriendlyErrorMessage(err)); },
  });
  const verify = useMutation({
    mutationFn: (d: SsoDomain) => guarded(() => verifySsoDomain(orgId, d.domain_id)),
    onSuccess: (d) => {
      setProblem('');
      const ended = d.sessions_ended ? ` ${d.sessions_ended} password session${d.sessions_ended === 1 ? '' : 's'} ended.` : '';
      setStatus(`${d.domain} is shown to be the organization’s.${ended}`);
      void refresh();
    },
    onError: (err) => { setStatus(''); setProblem(getFriendlyErrorMessage(err)); },
  });
  const remove = useMutation({
    mutationFn: (d: SsoDomain) => guarded(() => removeSsoDomain(orgId, d.domain_id)).then(() => d),
    onSuccess: (d) => { setProblem(''); setStatus(`Removed ${d.domain}.`); void refresh(); },
    onError: (err) => { setStatus(''); setProblem(getFriendlyErrorMessage(err)); },
  });

  return (
    <section aria-labelledby={`${id}-h`} className="space-y-3">
      <h2 id={`${id}-h`} className="text-lg font-semibold text-ink">The organization&rsquo;s email domains</h2>
      <p className="text-sm text-archive">
        Single sign-on treats an email as the organization&rsquo;s only on a domain it has shown is its own, by
        publishing a TXT record in the domain&rsquo;s DNS. A domain can be shown to be one organization&rsquo;s only.
      </p>
      {domains.length === 0 ? (
        <p className="text-sm text-archive">No domains yet.</p>
      ) : (
        <ul className="space-y-3">
          {domains.map((d) => (
            <li key={d.domain_id} className="border border-lichen rounded-lg p-3 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-ink">{d.domain}</span>
                <span className={`text-sm ${d.verified_at ? 'text-semantic-success' : 'text-archive'}`}>
                  {d.verified_at
                    ? `Shown ${formatDateShort(d.verified_at)}${d.verified_how === 'platform_admin' ? ' (by a platform administrator)' : ''}`
                    : 'Not shown yet'}
                </span>
              </div>
              {!d.verified_at && (
                <div className="text-sm text-ink space-y-1">
                  <p>Add a TXT record:</p>
                  <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                    <dt className="text-archive">Name</dt>
                    <dd><code className="break-all">{d.txt_name}</code></dd>
                    <dt className="text-archive">Value</dt>
                    <dd><code className="break-all">{d.txt_value}</code></dd>
                  </dl>
                </div>
              )}
              {canManage && (
                <div className="flex flex-wrap gap-2">
                  {!d.verified_at && (
                    <button type="button" className={secondaryButton} disabled={verify.isPending}
                      aria-label={`Check the TXT record for ${d.domain}`} onClick={() => verify.mutate(d)}>
                      Check the TXT record
                    </button>
                  )}
                  <button type="button" className={secondaryButton} disabled={remove.isPending}
                    aria-label={`Remove ${d.domain}`} onClick={() => remove.mutate(d)}>
                    Remove
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {canManage && (
        <form className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => { e.preventDefault(); if (domain.trim() && !add.isPending) add.mutate(); }}>
          <div className="grow min-w-[16rem]">
            <label htmlFor={`${id}-domain`} className="block text-sm font-medium text-ink mb-1">Add a domain</label>
            <input id={`${id}-domain`} value={domain} maxLength={253} className={fieldClass} placeholder="library.example.org"
              onChange={(e) => setDomain(e.target.value)} />
          </div>
          <button type="submit" className={secondaryButton} aria-disabled={add.isPending || undefined}>Add</button>
        </form>
      )}
      {problem && <p role="alert" className="text-sm text-semantic-error">{problem}</p>}
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">{status}</div>
    </section>
  );
}

function RequestsSection({ orgId, canDecide, waiting }: { orgId: string; canDecide: boolean; waiting: number }) {
  const id = useId();
  const queryClient = useQueryClient();
  const guarded = useGuarded();
  const requests = useQuery({ queryKey: ssoRequestsQueryKey(orgId), queryFn: () => getSsoRequests(orgId) });
  const [roleFor, setRoleFor] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState('');
  const [status, setStatus] = useState('');
  const done = (message: string) => {
    setProblem('');
    setStatus(message);
    void queryClient.invalidateQueries({ queryKey: ssoRequestsQueryKey(orgId) });
    void queryClient.invalidateQueries({ queryKey: ssoSettingsQueryKey(orgId) });
  };
  const approve = useMutation({
    mutationFn: ({ requestId, roleId }: { requestId: string; roleId: string; who: string }) =>
      guarded(() => approveSsoRequest(orgId, requestId, roleId)),
    onSuccess: (_r, v) => done(`${v.who} is now a member.`),
    onError: (err) => { setStatus(''); setProblem(getFriendlyErrorMessage(err)); },
  });
  const decline = useMutation({
    mutationFn: ({ requestId }: { requestId: string; who: string }) => guarded(() => declineSsoRequest(orgId, requestId)),
    onSuccess: (_r, v) => done(`Declined ${v.who}.`),
    onError: (err) => { setStatus(''); setProblem(getFriendlyErrorMessage(err)); },
  });
  const roles = requests.data?.roles ?? [];

  return (
    <section aria-labelledby={`${id}-h`} className="space-y-3">
      <h2 id={`${id}-h`} className="text-lg font-semibold text-ink">
        Waiting for access{waiting ? ` (${waiting})` : ''}
      </h2>
      <p className="text-sm text-archive">
        People who signed in with the service but aren&rsquo;t members. They have no access until approved.
      </p>
      {requests.isError && <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(requests.error)}</p>}
      {requests.data && requests.data.requests.length === 0 && <p className="text-sm text-archive">No one is waiting.</p>}
      {requests.data && requests.data.requests.length > 0 && (
        <ul className="space-y-2">
          {requests.data.requests.map((r) => {
            const who = person(r);
            const roleId = roleFor[r.request_id] ?? '';
            return (
              <li key={r.request_id} className="border border-lichen rounded-lg p-3 flex flex-wrap items-end gap-3">
                <div className="grow">
                  <p className="text-sm font-medium text-ink">{who}</p>
                  <p className="text-xs text-archive">Asked {formatDateShort(r.requested_at)}</p>
                </div>
                {canDecide && (
                  <>
                    <div>
                      <label htmlFor={`${id}-role-${r.request_id}`} className="block text-xs text-archive mb-1">
                        Role for {who}
                      </label>
                      <select id={`${id}-role-${r.request_id}`} value={roleId} className={fieldClass}
                        onChange={(e) => setRoleFor({ ...roleFor, [r.request_id]: e.target.value })}>
                        <option value="">Choose a role…</option>
                        {roles.map((role) => <option key={role.role_id} value={role.role_id}>{role.display_name}</option>)}
                      </select>
                    </div>
                    <button type="button" className={`btn-primary text-sm min-h-[44px] ${focusRing}`}
                      disabled={!roleId || approve.isPending} aria-label={`Approve ${who}`}
                      onClick={() => approve.mutate({ requestId: r.request_id, roleId, who })}>
                      Approve
                    </button>
                    <button type="button" className={secondaryButton} disabled={decline.isPending}
                      aria-label={`Decline ${who}`} onClick={() => decline.mutate({ requestId: r.request_id, who })}>
                      Decline
                    </button>
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {!canDecide && requests.data && requests.data.requests.length > 0 && (
        <p className="text-sm text-accessible-gray">Approving people requires permission to add users.</p>
      )}
      {problem && <p role="alert" className="text-sm text-semantic-error">{problem}</p>}
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">{status}</div>
    </section>
  );
}

function LinksSection({ orgId, canManage }: { orgId: string; canManage: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const guarded = useGuarded();
  const links = useQuery({ queryKey: ssoIdentitiesQueryKey(orgId), queryFn: () => getSsoIdentities(orgId) });
  const [problem, setProblem] = useState('');
  const [status, setStatus] = useState('');
  const unlink = useMutation({
    mutationFn: ({ identityId }: { identityId: string; who: string }) => guarded(() => unlinkSsoIdentity(orgId, identityId)),
    onSuccess: (_r, v) => {
      setProblem('');
      setStatus(`Unlinked ${v.who}. Their sessions from the service ended.`);
      void queryClient.invalidateQueries({ queryKey: ssoIdentitiesQueryKey(orgId) });
    },
    onError: (err) => { setStatus(''); setProblem(getFriendlyErrorMessage(err)); },
  });

  return (
    <section aria-labelledby={`${id}-h`} className="space-y-3">
      <h2 id={`${id}-h`} className="text-lg font-semibold text-ink">Linked accounts</h2>
      <p className="text-sm text-archive">
        Who signs in with an account at the service. Unlinking ends their sessions from it; they are linked again
        the next time they sign in with it, if their verified email there is on one of the organization&rsquo;s domains.
      </p>
      {links.isError && <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(links.error)}</p>}
      {links.data && links.data.identities.length === 0 && <p className="text-sm text-archive">No one yet.</p>}
      {links.data && links.data.identities.length > 0 && (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-archive">
              <th scope="col" className="py-2 pr-3 font-medium">Person</th>
              <th scope="col" className="py-2 pr-3 font-medium">Linked</th>
              <th scope="col" className="py-2 pr-3 font-medium">Last signed in</th>
              {canManage && <th scope="col" className="py-2 font-medium"><span className="sr-only">Unlink</span></th>}
            </tr>
          </thead>
          <tbody>
            {links.data.identities.map((i) => {
              const who = person(i);
              return (
                <tr key={i.identity_id} className="border-t border-lichen">
                  <td className="py-2 pr-3 text-ink">{who}</td>
                  <td className="py-2 pr-3 text-ink">{formatDateShort(i.linked_at)}</td>
                  <td className="py-2 pr-3 text-ink">{i.last_used_at ? formatDateShort(i.last_used_at) : '—'}</td>
                  {canManage && (
                    <td className="py-2 text-right">
                      <button type="button" className={secondaryButton} disabled={unlink.isPending}
                        aria-label={`Unlink ${who}`} onClick={() => unlink.mutate({ identityId: i.identity_id, who })}>
                        Unlink
                      </button>
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {problem && <p role="alert" className="text-sm text-semantic-error">{problem}</p>}
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">{status}</div>
    </section>
  );
}
