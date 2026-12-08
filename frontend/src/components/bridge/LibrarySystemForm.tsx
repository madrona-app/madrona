/**
 * LibrarySystemForm — connect a library's catalog to Bridge, or change its
 * connection: which library system it is, where its Z39.50 server is, and how
 * its records say who has a copy. It can be tried out before it is saved.
 *
 * A saved password isn't sent back; it is kept unless another is typed or it
 * is removed, and isn't sent to a server it wasn't given for.
 * Backend: routers/connectors.py, routers/ill_libraries.py (try),
 * connectors/core/library_system.py.
 */
import { useId, useState, type FormEvent } from 'react';
import { CheckCircle, XCircle } from 'lucide-react';
import { createConnectorInstance, updateConnectorInstance } from '../../lib/api';
import { tryIllConnection, type IllTryResult } from '../../lib/api/ill';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import type { ConnectorInstance } from '../../lib/schemas';
import { formatNumber } from '@/lib/formatters';
import { Labelled, Tick } from './illUi';
import { button, fieldClass, focusRing } from './illStyles';
import {
  COPY_SUBFIELDS, configOf, formOf, LIBRARY_SYSTEMS, NEW_CONFIG, withSystem, type LibrarySystemConfig,
} from './librarySystems';

function Tried({ result }: { result: IllTryResult }) {
  const Icon = result.ok ? CheckCircle : XCircle;
  return (
    <div className={`border rounded-lg p-4 text-sm text-ink ${result.ok ? 'border-semantic-success/40' : 'border-semantic-error/40'}`}>
      <p className="flex items-start gap-2 font-medium">
        <Icon size={18} aria-hidden="true" className={`shrink-0 mt-0.5 ${result.ok ? 'text-semantic-success' : 'text-semantic-error'}`} />
        {result.message}
      </p>
      {result.ok && !!result.found && (
        <dl className="mt-2 grid gap-x-4 gap-y-1 sm:grid-cols-[auto_1fr]">
          <dt className="text-archive">Titles found</dt><dd>{formatNumber(result.found)}</dd>
          <dt className="text-archive">Such as</dt><dd>{result.sample.join('; ') || '—'}</dd>
          <dt className="text-archive">Library codes on their copies</dt><dd>{result.library_codes.join(', ') || 'None'}</dd>
        </dl>
      )}
    </div>
  );
}

export default function LibrarySystemForm({ orgId, definitionId, instance, canEdit = true, onSaved, onCancel }: {
  orgId: string;
  definitionId: string;
  /** The connection being changed; none, a new one. */
  instance?: ConnectorInstance;
  canEdit?: boolean;
  onSaved: (saved: ConnectorInstance) => void;
  onCancel?: () => void;
}) {
  const id = useId();
  const savedConfig = instance?.config ?? {};
  const hasPassword = !!savedConfig.password;
  const [name, setName] = useState(instance?.name ?? '');
  const [form, setForm] = useState<LibrarySystemConfig>(() => (instance ? formOf(savedConfig) : NEW_CONFIG));
  const [on, setOn] = useState(instance ? instance.status !== 'disabled' : true);
  const [dropPassword, setDropPassword] = useState(false);
  const [busy, setBusy] = useState<'' | 'try' | 'save'>('');
  const [error, setError] = useState('');
  const [tried, setTried] = useState<IllTryResult | null>(null);

  const set = <K extends keyof LibrarySystemConfig>(key: K, value: LibrarySystemConfig[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
    setTried(null);
  };
  const text = (key: 'host' | 'port' | 'database' | 'user' | 'group' | 'copy_tag' | 'available_when' | 'seconds' | 'at_once') => ({
    value: form[key],
    onChange: (e: { target: { value: string } }) => set(key, e.target.value),
    className: fieldClass,
    autoComplete: 'off',
  });
  const config = () => configOf(form, form.password ? 'set' : hasPassword && !dropPassword ? 'keep' : 'clear');

  const tryIt = async () => {
    if (busy) return;
    setBusy('try');
    setError('');
    setTried(null);
    try {
      setTried(await tryIllConnection(orgId, config(), instance?.connector_instance_id));
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    }
    setBusy('');
  };

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (!name.trim()) {
      setError('Give the connection a name, such as the library’s.');
      return;
    }
    setBusy('save');
    setError('');
    try {
      const saved = instance
        ? await updateConnectorInstance(instance.connector_instance_id, {
          name: name.trim(), config: config(), status: on ? 'active' : 'disabled',
        })
        : await createConnectorInstance({
          organization_id: orgId, connector_definition_id: definitionId, name: name.trim(), config: config(),
        });
      set('password', '');
      setDropPassword(false);
      setBusy('');
      onSaved(saved);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
      setBusy('');
    }
  };

  const advanced = 'grid gap-4 sm:grid-cols-2';
  return (
    <form onSubmit={(e) => void save(e)} noValidate aria-label="Library system" className="bg-parchment border border-lichen rounded-lg p-6">
      <fieldset disabled={!canEdit} className="space-y-4 min-w-0">
        <div className="grid gap-4 sm:grid-cols-2">
          <Labelled label="Name" hint="Such as the library’s, or the group’s that shares it.">
            {(ids) => <input {...ids} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} className={fieldClass} />}
          </Labelled>
          <Labelled label="Library system" hint={LIBRARY_SYSTEMS[form.system]?.hint}>
            {(ids) => (
              <select {...ids} value={form.system} className={fieldClass}
                onChange={(e) => { setForm((f) => withSystem(f, e.target.value)); setTried(null); }}>
                {Object.entries(LIBRARY_SYSTEMS).map(([key, s]) => <option key={key} value={key}>{s.label}</option>)}
              </select>
            )}
          </Labelled>
        </div>
        <div className="grid gap-4 sm:grid-cols-[2fr_1fr_1fr]">
          <Labelled label="Z39.50 address" hint="Like catalog.example.org, with no http://.">
            {(ids) => <input {...ids} {...text('host')} />}
          </Labelled>
          <Labelled label="Port">{(ids) => <input {...ids} inputMode="numeric" {...text('port')} />}</Labelled>
          <Labelled label="Database">{(ids) => <input {...ids} {...text('database')} />}</Labelled>
        </div>

        <details className="border border-lichen rounded-lg" open={form.copies === 'custom' || undefined}>
          <summary className={`px-4 py-3 text-sm font-medium text-ink cursor-pointer rounded-lg ${focusRing}`}>
            Signing in, copies and limits
          </summary>
          <div className="px-4 pb-4 space-y-4">
            <div className={advanced}>
              <Labelled label="User name (if it asks for one)">{(ids) => <input {...ids} {...text('user')} />}</Labelled>
              <Labelled label="Password (if it asks for one)"
                hint={hasPassword ? 'One is saved. Leave this empty to keep it.' : undefined}>
                {(ids) => (
                  <input {...ids} type="password" autoComplete="new-password" value={form.password} className={fieldClass}
                    onChange={(e) => set('password', e.target.value)} />
                )}
              </Labelled>
              <Labelled label="Group (if it asks for one)">{(ids) => <input {...ids} {...text('group')} />}</Labelled>
              <div className="space-y-2 self-end pb-2">
                <Tick label="Connect securely (TLS)" checked={form.tls} onChange={(v) => set('tls', v)} />
                {hasPassword && !form.password && (
                  <Tick label="Remove the saved password" checked={dropPassword} onChange={(v) => { setDropPassword(v); setTried(null); }} />
                )}
              </div>
            </div>
            <div className={advanced}>
              <Labelled label="Where it says which copies are in">
                {(ids) => (
                  <select {...ids} value={form.copies} className={fieldClass}
                    onChange={(e) => set('copies', e.target.value as LibrarySystemConfig['copies'])}>
                    <option value="koha">Koha’s copies (952)</option>
                    <option value="alma">Alma’s availability (AVA)</option>
                    <option value="marc">MARC holdings (852): who has it, not whether it’s in</option>
                    <option value="opac">OPAC records</option>
                    <option value="custom">A field of its own</option>
                    <option value="none">It doesn’t say</option>
                  </select>
                )}
              </Labelled>
              {form.copies !== 'opac' && (
                <Labelled label="Record format">
                  {(ids) => (
                    <select {...ids} value={form.record_syntax} className={fieldClass}
                      onChange={(e) => set('record_syntax', e.target.value as LibrarySystemConfig['record_syntax'])}>
                      <option value="usmarc">MARC 21</option>
                      <option value="marcxml">MARCXML</option>
                      <option value="opac">OPAC</option>
                    </select>
                  )}
                </Labelled>
              )}
              <Labelled label="How it is asked for several words" hint="Try another if searches find too much or nothing.">
                {(ids) => (
                  <select {...ids} value={form.search_style} className={fieldClass}
                    onChange={(e) => set('search_style', e.target.value as LibrarySystemConfig['search_style'])}>
                    <option value="each_word">Each word, all of them found</option>
                    <option value="word_list">The words together, as a list</option>
                    <option value="phrase">The words together, as a phrase</option>
                  </select>
                )}
              </Labelled>
            </div>
            {form.copies === 'custom' && (
              <fieldset className="border border-lichen rounded-lg p-4">
                <legend className="px-1 text-sm font-medium text-ink">The field its copies are in</legend>
                <div className="grid gap-3 grid-cols-2 sm:grid-cols-3">
                  <Labelled label="MARC field" hint="Like 949.">{(ids) => <input {...ids} maxLength={3} {...text('copy_tag')} />}</Labelled>
                  {COPY_SUBFIELDS.map(([key, label]) => (
                    <Labelled key={key} label={`${label} subfield`}>
                      {(ids) => (
                        <input {...ids} maxLength={1} value={form.copy_subfields[key]} autoComplete="off" className={fieldClass}
                          onChange={(e) => set('copy_subfields', { ...form.copy_subfields, [key]: e.target.value })} />
                      )}
                    </Labelled>
                  ))}
                </div>
                <Labelled className="mt-3" label="A copy is in when its status is" hint="With a comma between them, like: Available, On shelf.">
                  {(ids) => <input {...ids} {...text('available_when')} />}
                </Labelled>
              </fieldset>
            )}
            <div className={advanced}>
              <Labelled label="Seconds to wait for an answer">{(ids) => <input {...ids} inputMode="numeric" {...text('seconds')} />}</Labelled>
              <Labelled label="Searches at once" hint="More wait their turn, so its server isn’t overrun.">
                {(ids) => <input {...ids} inputMode="numeric" {...text('at_once')} />}
              </Labelled>
            </div>
          </div>
        </details>

        {instance && (
          <Tick label="Search this catalog" hint="Turned off, interlibrary loan searches leave it out." checked={on} onChange={setOn} />
        )}

        {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
        <div role="status" id={`${id}-tried`}>
          {busy === 'try' && <p className="text-sm text-archive">Trying it…</p>}
          {tried && <Tried result={tried} />}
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
