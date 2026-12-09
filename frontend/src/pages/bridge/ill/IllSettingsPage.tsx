/**
 * IllSettingsPage — what is the same for every library in interlibrary loan.
 *
 * Route: /organizations/:orgId/bridge/ill/settings     Changing it takes ill.manage.
 * Backend: routers/ill_requests.py.
 */
import { useState, type FormEvent } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Settings } from 'lucide-react';
import { ILL_READER_LABELS, type IllReaderRequests } from '../../../lib/api/ill';
import { changeIllSettings, getIllSettings, illRequestKeys, type IllSettings } from '../../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { usePermissions } from '../../../hooks/usePermissions';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { Labelled, PageHeader, Tick } from '../../../components/bridge/illUi';
import { button, fieldClass, linkClass } from '../../../components/bridge/illStyles';

type NumberKey = { [K in keyof IllSettings]: IllSettings[K] extends number ? K : never }[keyof IllSettings];

const NUMBERS: { group: string; fields: { key: NumberKey; label: string; hint: string; min: number; max: number }[] }[] = [
  { group: 'Searching', fields: [] },
  {
    group: 'Asking',
    fields: [
      { key: 'respond_days', label: 'Days to answer', hint: 'Days the library asked is open. Then the next is asked.', min: 1, max: 30 },
      { key: 'outside_days', label: 'Days to answer, outside the group', hint: 'The same, for a library that isn’t one of yours.', min: 1, max: 30 },
      { key: 'max_lenders', label: 'Libraries to ask at most', hint: 'For one request. Then its library chooses what to do.', min: 1, max: 50 },
    ],
  },
  {
    group: 'Lending',
    fields: [
      { key: 'loan_days', label: 'Days a loan lasts', hint: 'From when it’s sent.', min: 1, max: 365 },
      { key: 'max_renewals', label: 'Times a loan can be renewed', hint: '0 for never.', min: 0, max: 20 },
      { key: 'renewal_days', label: 'Days a renewal adds', hint: 'The lending library can choose another day.', min: 1, max: 365 },
    ],
  },
  {
    group: 'Readers',
    fields: [
      { key: 'reader_limit', label: 'Things a reader can ask for at once', hint: 'Until each is on its way back. A library’s entry can say otherwise.', min: 1, max: 100 },
    ],
  },
  {
    group: 'Privacy',
    fields: [
      { key: 'forget_patron_days', label: 'Days until the reader is forgotten', hint: 'After the request is closed.', min: 0, max: 3650 },
    ],
  },
];
const FIELDS = NUMBERS.flatMap((g) => g.fields);

function Form({ settings, canEdit, onSave }: {
  settings: IllSettings;
  canEdit: boolean;
  onSave: (s: Omit<IllSettings, 'reader_address'>) => Promise<void>;
}) {
  const [form, setForm] = useState(() => ({
    ...(Object.fromEntries(FIELDS.map((f) => [f.key, String(settings[f.key])])) as Record<NumberKey, string>),
    editions_apart: settings.editions_apart,
    spread_requests: settings.spread_requests,
    reader_pages: settings.reader_pages,
    reader_requests: settings.reader_requests,
    email_readers: settings.email_readers,
    reader_note: settings.reader_note ?? '',
  }));
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [saving, setSaving] = useState(false);
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    setStatus('');
    const wrong = FIELDS.find((f) => !/^\d+$/.test(form[f.key].trim()) || Number(form[f.key]) < f.min || Number(form[f.key]) > f.max);
    if (wrong) {
      setError(`${wrong.label}: give a number from ${wrong.min} to ${wrong.max}.`);
      return;
    }
    setError('');
    setSaving(true);
    try {
      await onSave({
        ...(Object.fromEntries(FIELDS.map((f) => [f.key, Number(form[f.key])])) as Record<NumberKey, number>),
        editions_apart: form.editions_apart,
        spread_requests: form.spread_requests,
        reader_pages: form.reader_pages,
        reader_requests: form.reader_requests,
        email_readers: form.email_readers,
        reader_note: form.reader_note.trim() || null,
      });
      setStatus('Saved');
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };
  return (
    <form onSubmit={(e) => void save(e)} noValidate aria-label="Settings" className="bg-parchment border border-lichen rounded-lg px-6 py-4 space-y-6">
      {NUMBERS.map(({ group, fields }) => (
        <fieldset key={group} disabled={!canEdit}>
          <legend className="text-base font-medium text-ink mb-2">{group}</legend>
          {group === 'Readers' && (
            <div className="space-y-3 mb-3">
              <Tick label="Pages for readers" hint="Anyone can search every library there, and see what they’ve asked for."
                checked={form.reader_pages} onChange={(reader_pages) => setForm({ ...form, reader_pages })} />
              {settings.reader_pages && (
                <p className="text-sm text-ink">
                  They’re at <a href={settings.reader_address} target="_blank" rel="noreferrer" className={`${linkClass} break-all`}>
                    {settings.reader_address}<span className="sr-only"> (opens in a new tab)</span>
                  </a>
                </p>
              )}
              <div className="grid gap-3 sm:grid-cols-2">
                <Labelled label="May readers ask for things themselves?"
                  hint="A library’s entry can say otherwise. Other libraries are asked at once only if the reader’s own library’s system knows their card and PIN.">
                  {(ids) => (
                    <select {...ids} value={form.reader_requests} className={fieldClass}
                      onChange={(e) => setForm({ ...form, reader_requests: e.target.value as IllReaderRequests })}>
                      {Object.entries(ILL_READER_LABELS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                    </select>
                  )}
                </Labelled>
                <Labelled label="What to tell readers" hint="At the top of their pages.">
                  {(ids) => (
                    <textarea {...ids} rows={3} maxLength={2000} value={form.reader_note} className={fieldClass}
                      onChange={(e) => setForm({ ...form, reader_note: e.target.value })} />
                  )}
                </Labelled>
              </div>
              <Tick label="Email readers" hint="When what they asked for comes, is due and is overdue. A library’s entry can say otherwise."
                checked={form.email_readers} onChange={(email_readers) => setForm({ ...form, email_readers })} />
            </div>
          )}
          {group === 'Searching' && (
            <Tick label="Show each edition by itself" hint="Otherwise, the same title and author in the same format are shown together, whatever the year."
              checked={form.editions_apart} onChange={(editions_apart) => setForm({ ...form, editions_apart })} />
          )}
          {fields.length > 0 && <div className="grid gap-3 sm:grid-cols-3">
            {fields.map((f) => (
              <Labelled key={f.key} label={f.label} hint={f.hint}>
                {(ids) => (
                  <input {...ids} inputMode="numeric" maxLength={4} value={form[f.key]} className={fieldClass}
                    onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
                )}
              </Labelled>
            ))}
          </div>}
          {group === 'Lending' && <p className="text-xs text-archive mt-2">A library’s entry can say otherwise for what it lends.</p>}
          {group === 'Asking' && (
            <div className="mt-3">
              <Tick label="Spread requests evenly" hint="Of the libraries that could lend it, ask those asked least recently first."
                checked={form.spread_requests} onChange={(spread_requests) => setForm({ ...form, spread_requests })} />
            </div>
          )}
        </fieldset>
      ))}
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      {canEdit && (
        <div className="flex items-center gap-3">
          <button type="submit" aria-disabled={saving || undefined} className={button.primary}>{saving ? 'Saving…' : 'Save'}</button>
          <p role="status" className="text-sm text-ink">{status}</p>
        </div>
      )}
    </form>
  );
}

export default function IllSettingsPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const key = illRequestKeys.settings(orgId);
  const { data, error, isLoading } = useQuery({ queryKey: key, queryFn: () => getIllSettings(orgId) });
  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader icon={Settings} title="Interlibrary loan settings" intro="The same for every library." />
      {isLoading && <MadronaLoader />}
      {error && <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(error)}</p>}
      {data && (
        <Form settings={data} canEdit={hasPermission('ill.manage')}
          onSave={async (s) => { queryClient.setQueryData(key, await changeIllSettings(orgId, s)); }} />
      )}
    </div>
  );
}
