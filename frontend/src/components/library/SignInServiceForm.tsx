/**
 * SignInServiceForm — in Library settings, with patron accounts: the
 * library's outside sign-in service (OpenID Connect), with which patrons who
 * have linked their account there may sign in to the public catalog. Its
 * name, its issuer address, the client id and secret it gave the library
 * (the secret kept encrypted and never shown), the redirect address to give
 * it, and whether it is on. Backend: routers/library_settings.py,
 * services/library_patron_oidc.py.
 */
import { useId, useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { librarySettingsQueryKey, updateLibrarySettings, type LibrarySettings } from '../../lib/api/library';
import { getFriendlyErrorMessage } from '../../lib/apiClient';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

export default function SignInServiceForm({ orgId, saved, accountsOn, canManage }: {
  orgId: string;
  saved: LibrarySettings;
  accountsOn: boolean;
  canManage: boolean;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const [enabled, setEnabled] = useState(!!saved.catalog_oidc_enabled);
  const [label, setLabel] = useState(saved.catalog_oidc_label ?? '');
  const [issuer, setIssuer] = useState(saved.catalog_oidc_issuer ?? '');
  const [clientId, setClientId] = useState(saved.catalog_oidc_client_id ?? '');
  const [secret, setSecret] = useState('');
  const [removeSecret, setRemoveSecret] = useState(false);
  const [problem, setProblem] = useState('');
  const [status, setStatus] = useState('');

  const mutation = useMutation({
    mutationFn: (body: Partial<LibrarySettings>) => updateLibrarySettings(orgId, body),
    onSuccess: (next) => {
      queryClient.setQueryData(librarySettingsQueryKey(orgId), next);
      setSecret('');
      setRemoveSecret(false);
      setProblem('');
      setStatus(next.catalog_oidc_enabled
        ? `Saved. Patrons who link their ${next.catalog_oidc_label || 'sign-in service'} account can sign in with it.`
        : 'Saved. Patrons don’t sign in with another service.');
    },
    onError: (err) => { setStatus(''); setProblem(getFriendlyErrorMessage(err)); },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mutation.isPending) return;
    setStatus('');
    if (enabled && (!issuer.trim() || !clientId.trim())) {
      setProblem('Give the sign-in service’s address and client ID before turning it on.');
      return;
    }
    const body: Partial<LibrarySettings> = {
      catalog_oidc_enabled: enabled,
      catalog_oidc_label: label.trim() || null,
      catalog_oidc_issuer: issuer.trim() || null,
      catalog_oidc_client_id: clientId.trim() || null,
    };
    if (secret) body.catalog_oidc_client_secret = secret;
    else if (removeSecret) body.catalog_oidc_client_secret = '';
    setProblem('');
    mutation.mutate(body);
  };

  return (
    <form onSubmit={submit} noValidate aria-label="The sign-in service" className="space-y-4">
      <p className="text-sm text-archive">
        Patrons can sign in with an outside sign-in service that uses OpenID Connect, such as a state&rsquo;s sign-in for
        its residents. A patron links their account there once, from their catalog account, after signing in with their
        card or email; the service never decides which patron someone is.
        {!accountsOn && ' Patron accounts must be on for this to work.'}
      </p>
      <div className="flex items-center gap-2">
        <input type="checkbox" id={`${id}-on`} checked={enabled} disabled={!canManage} className="h-4 w-4"
          onChange={(e) => { setEnabled(e.target.checked); setStatus(''); }} />
        <label htmlFor={`${id}-on`} className="text-sm text-ink">Patrons may sign in with it</label>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-label`} className="block text-sm font-medium text-ink mb-1">Name patrons know it by</label>
          <input id={`${id}-label`} value={label} maxLength={60} readOnly={!canManage} className={fieldClass}
            onChange={(e) => setLabel(e.target.value)} />
        </div>
        <div>
          <label htmlFor={`${id}-issuer`} className="block text-sm font-medium text-ink mb-1">Its issuer address</label>
          <input id={`${id}-issuer`} value={issuer} maxLength={500} readOnly={!canManage} inputMode="url"
            aria-describedby={`${id}-issuer-hint`} className={fieldClass} onChange={(e) => setIssuer(e.target.value)} />
          <p id={`${id}-issuer-hint`} className="text-xs text-archive mt-1">Starts with https://, like https://login.example.gov/oauth2/default.</p>
        </div>
        <div>
          <label htmlFor={`${id}-client`} className="block text-sm font-medium text-ink mb-1">Client ID</label>
          <input id={`${id}-client`} value={clientId} maxLength={255} readOnly={!canManage} className={fieldClass}
            onChange={(e) => setClientId(e.target.value)} />
        </div>
        <div>
          <label htmlFor={`${id}-secret`} className="block text-sm font-medium text-ink mb-1">Client secret (optional)</label>
          <input id={`${id}-secret`} type="password" value={secret} maxLength={1000} readOnly={!canManage} autoComplete="off"
            aria-describedby={`${id}-secret-hint`} className={fieldClass} onChange={(e) => setSecret(e.target.value)} />
          <p id={`${id}-secret-hint`} className="text-xs text-archive mt-1">
            {saved.catalog_oidc_client_secret_set ? 'One is kept, encrypted. Enter a new one to replace it.' : 'None kept.'}
          </p>
          {saved.catalog_oidc_client_secret_set && canManage && (
            <div className="flex items-center gap-2 mt-1">
              <input type="checkbox" id={`${id}-remove`} checked={removeSecret} className="h-4 w-4"
                onChange={(e) => setRemoveSecret(e.target.checked)} />
              <label htmlFor={`${id}-remove`} className="text-sm text-ink">Remove the kept secret</label>
            </div>
          )}
        </div>
      </div>
      {saved.catalog_oidc_redirect_uri && (
        <p className="text-sm text-ink">
          Give the service this redirect address: <code className="break-all">{saved.catalog_oidc_redirect_uri}</code>
        </p>
      )}
      {problem && <p role="alert" className="text-sm text-semantic-error">{problem}</p>}
      {canManage ? (
        <button type="submit" aria-disabled={mutation.isPending || undefined} className={`btn-primary text-sm min-h-[44px] ${focusRing}`}>
          {mutation.isPending ? 'Saving…' : 'Save the sign-in service'}
        </button>
      ) : (
        <p className="text-sm text-accessible-gray">Changing this requires permission to manage the library&apos;s settings.</p>
      )}
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">{status}</div>
    </form>
  );
}
