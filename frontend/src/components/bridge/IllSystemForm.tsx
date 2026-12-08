/**
 * IllSystemForm — connect another interlibrary loan system to Bridge, or change
 * its connection: what kind it is, where it is, and how to sign in to it. It
 * can be tried out before it is saved.
 *
 * Saved passwords aren't sent back; one is kept unless another is typed or it
 * is removed, and isn't sent to a server it wasn't given for.
 * Backend: routers/connectors.py, routers/ill_systems.py (try),
 * connectors/core/ill_system.py.
 */
import { useId, useState, type FormEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { CheckCircle, XCircle } from 'lucide-react';
import { createConnectorInstance, updateConnectorInstance } from '../../lib/api';
import { getIllSystems, illKeys, tryIllSystem, type IllSystemKind } from '../../lib/api/ill';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import type { ConnectorInstance } from '../../lib/schemas';
import { Labelled, Tick } from './illUi';
import { button, fieldClass } from './illStyles';
import { ILL_SYSTEM_KINDS, NEW_SYSTEM, systemConfigOf, systemFormOf, type IllSystemConfig } from './illSystems';

/** Where an ISO 18626 system is to send its messages. */
function Address({ orgId, instanceId }: { orgId: string; instanceId: string }) {
  const [status, setStatus] = useState('');
  // Those who may change connections needn't run interlibrary loan.
  const { data } = useQuery({ queryKey: illKeys.systems(orgId), queryFn: () => getIllSystems(orgId), retry: false });
  const address = data?.items.find((s) => s.connector_instance_id === instanceId)?.address;
  if (!address) return null;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(address);
      setStatus('Copied');
    } catch {
      setStatus('It couldn’t be copied. Select it, then copy it.');
    }
  };
  return (
    <div>
      <div className="flex flex-wrap items-start gap-2">
        <Labelled className="flex-1 min-w-[16rem]" label="Where it sends messages to you"
          hint="Give this to whoever runs the other system, and nobody else: anyone who has it can send you requests.">
          {(ids) => (
            <input {...ids} readOnly value={address} className={`${fieldClass} font-mono text-xs`} onFocus={(e) => e.target.select()} />
          )}
        </Labelled>
        <button type="button" className={`${button.secondary} mt-6`} onClick={() => void copy()}>Copy</button>
      </div>
      <p role="status" className="text-sm text-archive">{status}</p>
    </div>
  );
}

export default function IllSystemForm({ orgId, definitionId, instance, canEdit = true, onSaved, onCancel }: {
  orgId: string;
  definitionId: string;
  /** The connection being changed; none, a new one. */
  instance?: ConnectorInstance;
  canEdit?: boolean;
  onSaved: (saved: ConnectorInstance) => void;
  onCancel?: () => void;
}) {
  const id = useId();
  const saved = instance?.config ?? {};
  const has = { password: !!saved.password, api_key: !!saved.api_key };
  const [name, setName] = useState(instance?.name ?? '');
  const [form, setForm] = useState<IllSystemConfig>(() => (instance ? systemFormOf(saved) : NEW_SYSTEM));
  const [on, setOn] = useState(instance ? instance.status !== 'disabled' : true);
  const [drop, setDrop] = useState(false);
  const [busy, setBusy] = useState<'' | 'try' | 'save'>('');
  const [error, setError] = useState('');
  const [tried, setTried] = useState<{ ok: boolean; message: string } | null>(null);

  const set = (change: Partial<IllSystemConfig>) => {
    setForm((f) => ({ ...f, ...change }));
    setTried(null);
  };
  const text = (key: Exclude<keyof IllSystemConfig, 'kind'>, maxLength = 255) => ({
    value: form[key], maxLength, className: fieldClass, autoComplete: 'off',
    onChange: (e: { target: { value: string } }) => set({ [key]: e.target.value }),
  });
  const secret = (key: 'password' | 'api_key') => ({ ...text(key), type: 'password', autoComplete: 'new-password' });
  const kept = (key: 'password' | 'api_key') => (has[key] ? 'One is saved. Leave this empty to keep it.' : undefined);
  const becomes = (key: 'password' | 'api_key') => (
    form[key] ? 'set' : has[key] && !(key === 'password' && drop) ? 'keep' : 'clear'
  );
  const config = () => systemConfigOf(form, becomes('password'), becomes('api_key'));

  const tryIt = async () => {
    if (busy) return;
    setBusy('try');
    setError('');
    setTried(null);
    try {
      setTried(await tryIllSystem(orgId, config(), instance?.connector_instance_id));
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    }
    setBusy('');
  };

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (!name.trim()) {
      setError('Give the connection a name, such as the other group’s.');
      return;
    }
    setBusy('save');
    setError('');
    try {
      const done = instance
        ? await updateConnectorInstance(instance.connector_instance_id, {
          name: name.trim(), config: config(), status: on ? 'active' : 'disabled',
        })
        : await createConnectorInstance({
          organization_id: orgId, connector_definition_id: definitionId, name: name.trim(), config: config(),
        });
      set({ password: '', api_key: '' });
      setDrop(false);
      setBusy('');
      onSaved(done);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
      setBusy('');
    }
  };

  const kind = ILL_SYSTEM_KINDS[form.kind];
  const Icon = tried?.ok ? CheckCircle : XCircle;
  return (
    <form onSubmit={(e) => void save(e)} noValidate aria-label="Interlibrary loan system" className="bg-parchment border border-lichen rounded-lg p-6">
      <fieldset disabled={!canEdit} className="space-y-4 min-w-0">
        <div className="grid gap-4 sm:grid-cols-2">
          <Labelled label="Name" hint="Such as the other group’s, or its system’s.">
            {(ids) => <input {...ids} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} className={fieldClass} />}
          </Labelled>
          <Labelled label="How it is reached" hint={kind.hint}>
            {(ids) => (
              <select {...ids} value={form.kind} className={fieldClass} onChange={(e) => set({ kind: e.target.value as IllSystemKind })}>
                {Object.entries(ILL_SYSTEM_KINDS).map(([key, k]) => <option key={key} value={key}>{k.label}</option>)}
              </select>
            )}
          </Labelled>
        </div>
        <Labelled label={kind.url} hint={kind.urlHint}>
          {(ids) => <input {...ids} {...text('url', 1000)} type="url" />}
        </Labelled>
        {form.kind === 'iso18626' && (
          <>
            <Labelled label="Your group’s symbol" hint="What the other system knows your group by: a type and a value, like ISIL:US-MB.">
              {(ids) => <input {...ids} {...text('symbol', 100)} />}
            </Labelled>
            <div className="grid gap-4 sm:grid-cols-2">
              <Labelled label="Account (if it asks for one)">{(ids) => <input {...ids} {...text('user')} />}</Labelled>
              <Labelled label="Security code (if it asks for one)" hint={kept('password')}>
                {(ids) => <input {...ids} {...secret('password')} />}
              </Labelled>
            </div>
            {has.password && !form.password && (
              <Tick label="Remove the saved security code" checked={drop} onChange={(v) => { setDrop(v); setTried(null); }} />
            )}
          </>
        )}
        {form.kind === 'illiad' && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Labelled label="ILLiad user" hint="The user in ILLiad that requests are made as. Readers’ names aren’t sent.">
              {(ids) => <input {...ids} {...text('user')} />}
            </Labelled>
            <Labelled label="API key" hint={kept('api_key') ?? 'Whoever runs ILLiad makes one, in its Customization Manager.'}>
              {(ids) => <input {...ids} {...secret('api_key')} />}
            </Labelled>
          </div>
        )}
        {instance && form.kind === 'iso18626' && saved.kind === 'iso18626' && (
          <Address orgId={orgId} instanceId={instance.connector_instance_id} />
        )}
        {instance && (
          <Tick label="Use this system" hint="Turned off, its libraries are asked by hand." checked={on} onChange={setOn} />
        )}

        {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
        <div role="status" id={`${id}-tried`}>
          {busy === 'try' && <p className="text-sm text-archive">Trying it…</p>}
          {tried && (
            <p className={`flex items-start gap-2 border rounded-lg p-4 text-sm font-medium text-ink ${tried.ok ? 'border-semantic-success/40' : 'border-semantic-error/40'}`}>
              <Icon size={18} aria-hidden="true" className={`shrink-0 mt-0.5 ${tried.ok ? 'text-semantic-success' : 'text-semantic-error'}`} />
              {tried.message}
            </p>
          )}
        </div>
        {canEdit && (
          <div className="flex flex-wrap gap-2">
            <button type="submit" aria-disabled={busy !== '' || undefined} className={button.primary}>
              {busy === 'save' ? 'Saving…' : 'Save'}
            </button>
            <button type="button" onClick={() => void tryIt()} aria-disabled={busy !== '' || undefined} className={button.secondary}>
              Try it
            </button>
            {onCancel && <button type="button" onClick={onCancel} className={button.tertiary}>Cancel</button>}
          </div>
        )}
      </fieldset>
      {!canEdit && <p className="mt-4 text-sm text-archive">Changing it takes the permission to edit connectors.</p>}
    </form>
  );
}
