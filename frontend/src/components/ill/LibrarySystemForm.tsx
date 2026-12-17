/**
 * LibrarySystemForm — connect to a library's catalog, or change its
 * connection: which library system it is, where its Z39.50 server is if it has
 * one, how its records say who has a copy, where its readers' cards can be
 * checked, and where it is copied into the shared catalog from. It can be
 * tried out before it is saved.
 *
 * Saved passwords aren't sent back; one is kept unless another is typed or it
 * is removed, and isn't sent to a server it wasn't given for.
 * Backend: routers/ill_connections.py, routers/ill_libraries.py (try),
 * connectors/core/library_system.py.
 */
import { useId, useState, type FormEvent, type ReactNode } from 'react';
import { CheckCircle, XCircle } from 'lucide-react';
import {
  createIllConnection, tryIllConnection, updateIllConnection, type IllHarvest, type IllSavedConnection, type IllTryResult,
} from '../../lib/api/ill';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { formatNumber } from '@/lib/formatters';
import { Labelled, Tick } from './illUi';
import { button, fieldClass, focusRing } from './illStyles';
import {
  COPY_SUBFIELDS, configOf, formOf, HARVEST_LABELS, isFetched, LIBRARY_SYSTEMS, NEW_CONFIG, withAsked, withSystem,
  type LibrarySystemConfig,
} from './librarySystems';

function Outcome({ ok, children }: { ok: boolean; children: ReactNode }) {
  const Icon = ok ? CheckCircle : XCircle;
  return (
    <p className="flex items-start gap-2 font-medium">
      <Icon size={18} aria-hidden="true" className={`shrink-0 mt-0.5 ${ok ? 'text-semantic-success' : 'text-semantic-error'}`} />
      {children}
    </p>
  );
}

function Tried({ result }: { result: IllTryResult }) {
  const ok = result.ok && result.cards?.ok !== false && result.harvest?.ok !== false;
  return (
    <div className={`border rounded-lg p-4 text-sm text-ink ${ok ? 'border-semantic-success/40' : 'border-semantic-error/40'}`}>
      <Outcome ok={result.ok}>{(result.cards || result.harvest) && 'Searching: '}{result.message}</Outcome>
      {result.ok && !!result.found && (
        <dl className="mt-2 grid gap-x-4 gap-y-1 sm:grid-cols-[auto_1fr]">
          <dt className="text-archive">Titles found</dt><dd>{formatNumber(result.found)}</dd>
          <dt className="text-archive">Such as</dt><dd>{result.sample.join('; ') || '—'}</dd>
          <dt className="text-archive">Library codes on their copies</dt><dd>{result.library_codes.join(', ') || 'None'}</dd>
        </dl>
      )}
      {result.cards && <div className="mt-2"><Outcome ok={result.cards.ok}>Cards: {result.cards.message}</Outcome></div>}
      {result.harvest && <div className="mt-2"><Outcome ok={result.harvest.ok}>Copying: {result.harvest.message}</Outcome></div>}
    </div>
  );
}

export default function LibrarySystemForm({ orgId, instance, onSaved, onCancel }: {
  orgId: string;
  /** The connection being changed; none, a new one. */
  instance?: IllSavedConnection;
  onSaved: (saved: IllSavedConnection) => void;
  onCancel?: () => void;
}) {
  const id = useId();
  const savedConfig = instance?.config ?? {};
  const hasPassword = !!savedConfig.password;
  const hasSipPassword = !!savedConfig.sip_password;
  const hasHarvestPassword = !!savedConfig.harvest_password;
  const [name, setName] = useState(instance?.name ?? '');
  const [form, setForm] = useState<LibrarySystemConfig>(() => (instance ? formOf(savedConfig) : NEW_CONFIG));
  const [on, setOn] = useState(instance?.is_active ?? true);
  const [dropPassword, setDropPassword] = useState(false);
  const [dropSipPassword, setDropSipPassword] = useState(false);
  const [dropHarvestPassword, setDropHarvestPassword] = useState(false);
  const [busy, setBusy] = useState<'' | 'try' | 'save'>('');
  const [error, setError] = useState('');
  const [tried, setTried] = useState<IllTryResult | null>(null);

  const set = <K extends keyof LibrarySystemConfig>(key: K, value: LibrarySystemConfig[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
    setTried(null);
  };
  const text = (key: {
    [K in keyof LibrarySystemConfig]: string extends LibrarySystemConfig[K] ? K : never
  }[keyof LibrarySystemConfig]) => ({
    value: form[key],
    onChange: (e: { target: { value: string } }) => set(key, e.target.value),
    className: fieldClass,
    autoComplete: 'off',
  });
  const becomes = (typed: string, has: boolean, drop: boolean) => (typed ? 'set' : has && !drop ? 'keep' : 'clear');
  const config = () => configOf(form, {
    password: becomes(form.password, hasPassword, dropPassword),
    sip_password: becomes(form.sip_password, hasSipPassword, dropSipPassword),
    harvest_password: becomes(form.harvest_password, hasHarvestPassword, dropHarvestPassword),
  });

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
        ? await updateIllConnection(orgId, instance.connector_instance_id, { name: name.trim(), config: config(), is_active: on })
        : await createIllConnection(orgId, { type: 'library-system', name: name.trim(), config: config() });
      set('password', '');
      set('sip_password', '');
      set('harvest_password', '');
      setDropPassword(false);
      setDropSipPassword(false);
      setDropHarvestPassword(false);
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
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Labelled label="Name" hint="Such as the library’s, or the group’s that shares it.">
            {(ids) => <input {...ids} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} className={fieldClass} />}
          </Labelled>
          <Labelled label="Library system" hint={form.asked ? LIBRARY_SYSTEMS[form.system]?.hint : undefined}>
            {(ids) => (
              <select {...ids} value={form.system} className={fieldClass}
                onChange={(e) => { setForm((f) => withSystem(f, e.target.value)); setTried(null); }}>
                {Object.entries(LIBRARY_SYSTEMS).map(([key, s]) => <option key={key} value={key}>{s.label}</option>)}
              </select>
            )}
          </Labelled>
        </div>
        <Tick label="Its system can be searched from outside (Z39.50)"
          hint="If it can’t, its copied catalog is searched, and copies show as in or out as they were when it was last copied."
          checked={form.asked} onChange={(v) => { setForm((f) => withAsked(f, v)); setTried(null); }} />
        {form.asked && (
          <div className="grid gap-4 sm:grid-cols-[2fr_1fr_1fr]">
            <Labelled label="Z39.50 address" hint="Like catalog.example.org, with no http://.">
              {(ids) => <input {...ids} {...text('host')} />}
            </Labelled>
            <Labelled label="Port">{(ids) => <input {...ids} inputMode="numeric" {...text('port')} />}</Labelled>
            <Labelled label="Database">{(ids) => <input {...ids} {...text('database')} />}</Labelled>
          </div>
        )}

        <details className="border border-lichen rounded-lg" open={form.copies === 'custom' || undefined}>
          <summary className={`px-4 py-3 text-sm font-medium text-ink cursor-pointer rounded-lg ${focusRing}`}>
            {form.asked ? 'Signing in, copies and limits' : 'Copies'}
          </summary>
          <div className="px-4 pb-4 space-y-4">
            {form.asked && (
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
            )}
            <div className={advanced}>
              <Labelled label="Where it says which copies are in">
                {(ids) => (
                  <select {...ids} value={form.copies} className={fieldClass}
                    onChange={(e) => set('copies', e.target.value as LibrarySystemConfig['copies'])}>
                    <option value="koha">Koha’s copies (952)</option>
                    <option value="alma">Alma’s availability (AVA)</option>
                    <option value="marc">MARC holdings (852): who has it, not whether it’s in</option>
                    {form.asked && <option value="opac">OPAC records</option>}
                    <option value="custom">A field of its own</option>
                    <option value="none">It doesn’t say</option>
                  </select>
                )}
              </Labelled>
              {form.asked && form.copies !== 'opac' && (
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
              {form.asked && (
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
              )}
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
            {form.asked && (
              <div className={advanced}>
                <Labelled label="Seconds to wait for an answer">{(ids) => <input {...ids} inputMode="numeric" {...text('seconds')} />}</Labelled>
                <Labelled label="Searches at once" hint="More wait their turn, so its server isn’t overrun.">
                  {(ids) => <input {...ids} inputMode="numeric" {...text('at_once')} />}
                </Labelled>
              </div>
            )}
          </div>
        </details>

        <details className="border border-lichen rounded-lg" open={!!savedConfig.sip_host || undefined}>
          <summary className={`px-4 py-3 text-sm font-medium text-ink cursor-pointer rounded-lg ${focusRing}`}>
            Checking readers’ cards (SIP2)
          </summary>
          <div className="px-4 pb-4 space-y-4">
            <p className="text-sm text-archive">
              Readers can then sign in with their library card and PIN. Leave the address empty if the library has no SIP2 server.
            </p>
            <div className="grid gap-4 sm:grid-cols-[2fr_1fr]">
              <Labelled label="SIP2 address">{(ids) => <input {...ids} maxLength={255} {...text('sip_host')} />}</Labelled>
              <Labelled label="SIP2 port">{(ids) => <input {...ids} inputMode="numeric" {...text('sip_port')} />}</Labelled>
            </div>
            <Tick label="Connect to it securely (TLS)" hint="Without it, PINs are sent as they are typed." checked={form.sip_tls}
              onChange={(v) => set('sip_tls', v)} />
            <div className={advanced}>
              <Labelled label="SIP2 user name (if it asks for one)">{(ids) => <input {...ids} maxLength={255} {...text('sip_user')} />}</Labelled>
              <Labelled label="SIP2 password (if it asks for one)"
                hint={hasSipPassword ? 'One is saved. Leave this empty to keep it.' : undefined}>
                {(ids) => (
                  <input {...ids} type="password" maxLength={255} autoComplete="new-password" value={form.sip_password} className={fieldClass}
                    onChange={(e) => set('sip_password', e.target.value)} />
                )}
              </Labelled>
              <Labelled label="Location code (if it asks for one)">{(ids) => <input {...ids} maxLength={255} {...text('sip_location')} />}</Labelled>
              <Labelled label="Institution (if it asks for one)">{(ids) => <input {...ids} maxLength={255} {...text('sip_institution')} />}</Labelled>
            </div>
            {hasSipPassword && !form.sip_password && (
              <Tick label="Remove the saved SIP2 password" checked={dropSipPassword}
                onChange={(v) => { setDropSipPassword(v); setTried(null); }} />
            )}
          </div>
        </details>

        <details className="border border-lichen rounded-lg" open={!form.asked || (!!savedConfig.harvest && savedConfig.harvest !== 'none') || undefined}>
          <summary className={`px-4 py-3 text-sm font-medium text-ink cursor-pointer rounded-lg ${focusRing}`}>
            {form.asked ? 'Copying its catalog every night' : 'Copying its catalog'}
          </summary>
          <div className="px-4 pb-4 space-y-4">
            <p className="text-sm text-archive">
              {form.asked
                ? 'A search then finds what it has at once, even while its system isn’t answering, and asks its system only which copies are in.'
                : 'What was last copied is what is searched, so the more often it’s copied, the better.'}
            </p>
            <Labelled label="How it’s copied"
              hint={form.harvest === 'upload' ? 'Upload them on the Connections page, once this is saved.' : undefined}>
              {(ids) => (
                <select {...ids} value={form.harvest} className={fieldClass} onChange={(e) => set('harvest', e.target.value as IllHarvest)}>
                  {Object.entries(HARVEST_LABELS).filter(([key]) => form.asked || key !== 'none')
                    .map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              )}
            </Labelled>
            {isFetched(form.harvest) && (
              <>
                <Labelled label={form.harvest === 'oai' ? 'OAI-PMH address' : 'Web address of the file'}
                  hint={form.harvest === 'oai'
                    ? LIBRARY_SYSTEMS[form.system]?.oai ?? 'Its maker gives out the address.'
                    : 'All of its records, as MARC or MARCXML. It can be zipped or gzipped.'}>
                  {(ids) => <input {...ids} inputMode="url" maxLength={1000} {...text('harvest_url')} />}
                </Labelled>
                <div className={advanced}>
                  <Labelled label="User name for copying (if it asks for one)">
                    {(ids) => <input {...ids} maxLength={255} {...text('harvest_user')} />}
                  </Labelled>
                  <Labelled label="Password for copying (if it asks for one)"
                    hint={hasHarvestPassword ? 'One is saved. Leave this empty to keep it.' : undefined}>
                    {(ids) => (
                      <input {...ids} type="password" maxLength={255} autoComplete="new-password" value={form.harvest_password}
                        className={fieldClass} onChange={(e) => set('harvest_password', e.target.value)} />
                    )}
                  </Labelled>
                  {form.harvest === 'oai' && (
                    <Labelled label="Set (if only part is copied)">{(ids) => <input {...ids} maxLength={255} {...text('harvest_set')} />}</Labelled>
                  )}
                </div>
                {hasHarvestPassword && !form.harvest_password && (
                  <Tick label="Remove the saved password for copying" checked={dropHarvestPassword}
                    onChange={(v) => { setDropHarvestPassword(v); setTried(null); }} />
                )}
              </>
            )}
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
        <div className="flex flex-wrap gap-2">
          <button type="submit" aria-disabled={busy !== '' || undefined} className={button.primary}>
            {busy === 'save' ? 'Saving…' : 'Save'}
          </button>
          <button type="button" onClick={() => void tryIt()} aria-disabled={busy !== '' || undefined} className={button.secondary}>
            Try it
          </button>
          {onCancel && <button type="button" onClick={onCancel} className={button.tertiary}>Cancel</button>}
        </div>
      </div>
    </form>
  );
}
