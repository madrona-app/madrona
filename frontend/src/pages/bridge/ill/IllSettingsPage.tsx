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
import { changeIllSettings, getIllSettings, illRequestKeys, type IllSettings } from '../../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { usePermissions } from '../../../hooks/usePermissions';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { Labelled, PageHeader, Tick } from '../../../components/bridge/illUi';
import { button, fieldClass } from '../../../components/bridge/illStyles';

type NumberKey = Exclude<keyof IllSettings, 'spread_requests'>;

const NUMBERS: { group: string; fields: { key: NumberKey; label: string; hint: string; min: number; max: number }[] }[] = [
  {
    group: 'Asking',
    fields: [
      { key: 'respond_days', label: 'Days to answer', hint: 'Days the library asked is open. Then the next is asked.', min: 1, max: 30 },
      { key: 'max_lenders', label: 'Libraries to ask at most', hint: 'For one request. Then its library chooses what to do.', min: 1, max: 50 },
    ],
  },
  {
    group: 'Lending',
    fields: [
      { key: 'loan_days', label: 'Days a loan lasts', hint: 'From when it’s sent. A library’s entry can say otherwise.', min: 1, max: 365 },
      { key: 'max_renewals', label: 'Times a loan can be renewed', hint: '0 for never.', min: 0, max: 20 },
      { key: 'renewal_days', label: 'Days a renewal adds', hint: 'The lending library can choose another day.', min: 1, max: 365 },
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

function Form({ settings, canEdit, onSave }: { settings: IllSettings; canEdit: boolean; onSave: (s: IllSettings) => Promise<void> }) {
  const [form, setForm] = useState(() => ({
    ...(Object.fromEntries(FIELDS.map((f) => [f.key, String(settings[f.key])])) as Record<NumberKey, string>),
    spread_requests: settings.spread_requests,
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
        spread_requests: form.spread_requests,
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
          <div className="grid gap-3 sm:grid-cols-3">
            {fields.map((f) => (
              <Labelled key={f.key} label={f.label} hint={f.hint}>
                {(ids) => (
                  <input {...ids} inputMode="numeric" maxLength={4} value={form[f.key]} className={fieldClass}
                    onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
                )}
              </Labelled>
            ))}
          </div>
          {group === 'Asking' && (
            <div className="mt-3">
              <Tick label="Share the work out" hint="Of libraries as good to ask, those asked least lately are asked first."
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
    <div className="max-w-4xl mx-auto">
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
