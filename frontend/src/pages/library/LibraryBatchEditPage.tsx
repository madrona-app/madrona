/**
 * LibraryBatchEditPage — change many copies at once.
 *
 * Route: /organizations/:orgId/library/batch-edit
 *
 * Choose the copies (scan or paste barcodes, or take those at a location,
 * between call numbers, of a material type, with a status), then what to
 * change: their location, temporary location, types, status, flags, or a
 * note on each. Preview shows copy by copy what would change and what
 * can't (a copy on loan keeps its status, one declared lost stays lost);
 * applying, after a confirmation, changes the rest. Each change is in the
 * copy's record history. Takes library.edit.
 * Backend: routers/library_batch.py, services/library_batch.py.
 */
import { useId, useState, type FormEvent, type ReactNode } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ListChecks } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  batchEditLibraryItems,
  copyNotePrivateByDefault,
  COPY_NOTE_TYPES,
  getLibraryTypes,
  getShelvingLocations,
  type CopyNoteType,
  type LibraryBatchResult,
} from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import ConfirmDialog from '../../components/ConfirmDialog';
import {
  BATCH_FLAGS,
  BATCH_VALUES,
  CLEAR,
  batchRequest,
  emptyBatchForm,
  type BatchForm,
  type BatchValueKey,
  type FlagChoice,
} from '../../components/library/batchForm';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const STATUSES = [
  { value: 'available', label: 'Available' },
  { value: 'in_processing', label: 'In processing' },
  { value: 'missing', label: 'Missing' },
  { value: 'lost', label: 'Lost' },
];
// Statuses copies can be chosen by: these, and circulation's.
const ANY_STATUS = [
  ...STATUSES,
  { value: 'checked_out', label: 'Checked out' },
  { value: 'in_use', label: 'In use' },
  { value: 'paged', label: 'Paged' },
  { value: 'awaiting_pickup', label: 'Awaiting pickup' },
  { value: 'in_transit', label: 'In transit' },
];

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="bg-parchment rounded-lg border border-lichen shadow-sm">
      <div className="px-6 py-4 border-b border-lichen">
        <h2 id={id} className="text-lg font-semibold text-ink">{title}</h2>
      </div>
      <div className="px-6 py-5 space-y-4">{children}</div>
    </section>
  );
}

function Results({ result }: { result: LibraryBatchResult }) {
  const verb = result.applied ? 'Changed' : 'Would change';
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink">
        {verb} {formatNumber(result.changed)} of {formatNumber(result.total)} {result.total === 1 ? 'copy' : 'copies'}.
        {result.unchanged ? ` ${formatNumber(result.unchanged)} already as asked.` : ''}
        {result.refused ? ` ${formatNumber(result.refused)} can't be changed: see why below.` : ''}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">Copy by copy</caption>
          <thead>
            <tr className="text-left text-archive border-b border-lichen">
              <th scope="col" className="py-2 pr-4 font-medium">Barcode</th>
              <th scope="col" className="py-2 pr-4 font-medium">Title</th>
              <th scope="col" className="py-2 pr-4 font-medium">Call number</th>
              <th scope="col" className="py-2 pr-4 font-medium">{result.applied ? 'Changed' : 'Changes'}</th>
            </tr>
          </thead>
          <tbody>
            {result.copies.map((c) => (
              <tr key={c.item_id} className={`border-b border-lichen/60 align-top ${c.refused ? 'bg-semantic-warning/5' : ''}`}>
                <td className="py-2 pr-4 font-mono">{c.barcode ?? '—'}</td>
                <td className="py-2 pr-4">{c.title}</td>
                <td className="py-2 pr-4 font-mono text-xs">{c.call_number ?? ''}</td>
                <td className="py-2 pr-4">
                  {c.refused ? (
                    <span>Can&apos;t be changed: {c.refused}</span>
                  ) : c.changes.length === 0 && !c.note_added ? (
                    <span className="text-archive">Already as asked</span>
                  ) : (
                    <ul className="space-y-0.5">
                      {c.changes.map((ch) => (
                        <li key={ch.field}>{ch.field}: {ch.before} → {ch.after}</li>
                      ))}
                      {c.note_added && <li>A note added</li>}
                    </ul>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {result.total > result.copies.length && (
        <p className="text-xs text-archive">The first {formatNumber(result.copies.length)} of {formatNumber(result.total)} are listed.</p>
      )}
    </div>
  );
}

export default function LibraryBatchEditPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const id = useId();
  const { hasPermission } = usePermissions();
  const [form, setForm] = useState<BatchForm>(emptyBatchForm);
  const [result, setResult] = useState<LibraryBatchResult | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const choices = useQuery({
    queryKey: ['library-batch-choices', orgId],
    queryFn: async () => {
      const [locations, materialTypes, loanTypes] = await Promise.all([
        getShelvingLocations(orgId), getLibraryTypes(orgId, 'material-types'), getLibraryTypes(orgId, 'loan-types'),
      ]);
      return {
        locations: locations.items.map((l) => ({ id: l.location_id, name: l.path })),
        materialTypes: materialTypes.items.map((t) => ({ id: t.id, name: t.name })),
        loanTypes: loanTypes.items.map((t) => ({ id: t.id, name: t.name })),
      };
    },
    enabled: !!orgId,
  });
  const options: Record<BatchValueKey, { id: string; name: string }[]> = {
    location_id: choices.data?.locations ?? [],
    temporary_location_id: choices.data?.locations ?? [],
    material_type_id: choices.data?.materialTypes ?? [],
    loan_type_id: choices.data?.loanTypes ?? [],
    temporary_loan_type_id: choices.data?.loanTypes ?? [],
  };

  const update = (change: Partial<BatchForm>) => {
    setForm((f) => ({ ...f, ...change }));
    setResult(null);
  };

  const run = async (apply: boolean) => {
    const request = batchRequest(form);
    if (typeof request === 'string') { setError(request); return; }
    setError('');
    setBusy(true);
    try {
      setResult(await batchEditLibraryItems(orgId, request.select, request.changes, apply));
    } catch (err) {
      setResult(null);
      setError(getFriendlyErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  const preview = (e: FormEvent) => { e.preventDefault(); void run(false); };

  if (!hasPermission('library.edit')) {
    return (
      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
        <p className="text-sm text-ink">Changing copies takes permission to edit the catalog.</p>
      </div>
    );
  }

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6 min-w-0">
      <div>
        <h1 className="text-xl font-semibold text-ink flex items-center gap-2">
          <ListChecks size={22} aria-hidden="true" className="text-bark" />
          Batch edit
        </h1>
        <p className="text-sm text-accessible-gray mt-1">
          Change many copies at once: where they are, their types, status and flags, or add a note to each.
          Preview first; nothing changes until you apply it.
        </p>
      </div>

      <form onSubmit={preview} noValidate className="space-y-6">
        <Section id={`${id}-which`} title="Which copies">
          <fieldset>
            <legend className="sr-only">Choose copies</legend>
            {(['barcodes', 'filter'] as const).map((which) => (
              <label key={which} className="inline-flex items-center gap-2 text-sm text-ink mr-4">
                <input type="radio" name={`${id}-which`} checked={form.which === which} onChange={() => update({ which })} />
                {which === 'barcodes' ? 'These barcodes' : 'By location, type or status'}
              </label>
            ))}
          </fieldset>
          {form.which === 'barcodes' ? (
            <div>
              <label htmlFor={`${id}-barcodes`} className="block text-sm font-medium text-ink mb-1">Barcodes</label>
              <textarea id={`${id}-barcodes`} rows={5} value={form.barcodes} onChange={(e) => update({ barcodes: e.target.value })}
                className={`${fieldClass} font-mono`} aria-describedby={`${id}-barcodes-hint`} />
              <p id={`${id}-barcodes-hint`} className="text-xs text-archive mt-1">One a line, as scanned.</p>
            </div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor={`${id}-location`} className="block text-sm font-medium text-ink mb-1">At location</label>
                <select id={`${id}-location`} value={form.location} onChange={(e) => update({ location: e.target.value })} className={fieldClass}>
                  <option value="">Any</option>
                  {options.location_id.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor={`${id}-type`} className="block text-sm font-medium text-ink mb-1">Material type</label>
                <select id={`${id}-type`} value={form.materialType} onChange={(e) => update({ materialType: e.target.value })} className={fieldClass}>
                  <option value="">Any</option>
                  {options.material_type_id.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor={`${id}-from`} className="block text-sm font-medium text-ink mb-1">From call number</label>
                <input id={`${id}-from`} value={form.from} onChange={(e) => update({ from: e.target.value })} className={`${fieldClass} font-mono`} />
              </div>
              <div>
                <label htmlFor={`${id}-to`} className="block text-sm font-medium text-ink mb-1">To call number</label>
                <input id={`${id}-to`} value={form.to} onChange={(e) => update({ to: e.target.value })} className={`${fieldClass} font-mono`} />
              </div>
              <div>
                <label htmlFor={`${id}-status`} className="block text-sm font-medium text-ink mb-1">With status</label>
                <select id={`${id}-status`} value={form.status} onChange={(e) => update({ status: e.target.value })} className={fieldClass}>
                  <option value="">Any</option>
                  {ANY_STATUS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                </select>
              </div>
              <p className="text-xs text-archive sm:col-span-2">
                A location takes in those inside it, and copies kept there for now. In shelf order.
              </p>
            </div>
          )}
        </Section>

        <Section id={`${id}-change`} title="What to change">
          <div className="grid gap-4 sm:grid-cols-2">
            {BATCH_VALUES.map(({ key, label, clearLabel }) => (
              <div key={key}>
                <label htmlFor={`${id}-${key}`} className="block text-sm font-medium text-ink mb-1">{label}</label>
                <select id={`${id}-${key}`} value={form.values[key]}
                  onChange={(e) => update({ values: { ...form.values, [key]: e.target.value } })} className={fieldClass}>
                  <option value="">Leave as it is</option>
                  <option value={CLEAR}>{clearLabel}</option>
                  {options[key].map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                </select>
              </div>
            ))}
            <div>
              <label htmlFor={`${id}-new-status`} className="block text-sm font-medium text-ink mb-1">Status</label>
              <select id={`${id}-new-status`} value={form.newStatus} onChange={(e) => update({ newStatus: e.target.value })} className={fieldClass}>
                <option value="">Leave as it is</option>
                {STATUSES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
              </select>
            </div>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            {BATCH_FLAGS.map(({ key, label, setLabel, clearLabel }) => (
              <div key={key} className="space-y-2">
                <label htmlFor={`${id}-flag-${key}`} className="block text-sm font-medium text-ink">{label}</label>
                <select id={`${id}-flag-${key}`} value={form.flags[key]}
                  onChange={(e) => update({ flags: { ...form.flags, [key]: e.target.value as FlagChoice } })} className={fieldClass}>
                  <option value="">Leave as it is</option>
                  <option value="set">{setLabel}</option>
                  <option value="clear">{clearLabel}</option>
                </select>
                {form.flags[key] === 'set' && (
                  <div>
                    <label htmlFor={`${id}-reason-${key}`} className="block text-xs text-archive mb-1">Why ({label.toLowerCase()})</label>
                    <input id={`${id}-reason-${key}`} value={form.reasons[key]} maxLength={500}
                      onChange={(e) => update({ reasons: { ...form.reasons, [key]: e.target.value } })} className={fieldClass} />
                  </div>
                )}
              </div>
            ))}
          </div>
          <div className="space-y-3">
            <label className="flex items-center gap-2 text-sm text-ink">
              <input type="checkbox" checked={form.addNote} onChange={(e) => update({ addNote: e.target.checked })} />
              Add a note to each copy
            </label>
            {form.addNote && (
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor={`${id}-note-type`} className="block text-sm font-medium text-ink mb-1">Kind of note</label>
                  <select id={`${id}-note-type`} value={form.noteType} className={fieldClass}
                    onChange={(e) => {
                      const noteType = e.target.value as CopyNoteType;
                      update({ noteType, notePrivate: copyNotePrivateByDefault(noteType) });
                    }}>
                    {COPY_NOTE_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                  </select>
                </div>
                <div className="flex items-end">
                  <label className="flex items-center gap-2 text-sm text-ink">
                    <input type="checkbox" checked={form.notePrivate} onChange={(e) => update({ notePrivate: e.target.checked })} />
                    Staff only (kept from the public catalog)
                  </label>
                </div>
                <div className="sm:col-span-2">
                  <label htmlFor={`${id}-note`} className="block text-sm font-medium text-ink mb-1">Note</label>
                  <textarea id={`${id}-note`} rows={2} maxLength={4000} value={form.noteText}
                    onChange={(e) => update({ noteText: e.target.value })} className={fieldClass} />
                </div>
              </div>
            )}
          </div>
        </Section>

        {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" disabled={busy}
            className={`px-4 py-2 bg-bark text-parchment rounded-lg hover:bg-copper-dark disabled:opacity-60 ${focusRing}`}>
            {busy ? 'Working…' : 'Preview'}
          </button>
          {result && !result.applied && result.changed > 0 && (
            <button type="button" onClick={() => setConfirming(true)} disabled={busy}
              className={`px-4 py-2 border border-bark text-copper-dark rounded-lg hover:bg-lichen/20 disabled:opacity-60 ${focusRing}`}>
              Apply to {formatNumber(result.changed)} {result.changed === 1 ? 'copy' : 'copies'}
            </button>
          )}
        </div>
      </form>

      {result && (
        <Section id={`${id}-result`} title={result.applied ? 'Done' : 'Preview'}>
          <div role="status" aria-live="polite">
            <Results result={result} />
          </div>
        </Section>
      )}

      <ConfirmDialog
        isOpen={confirming}
        onClose={() => setConfirming(false)}
        onConfirm={() => { setConfirming(false); void run(true); }}
        title={`Change ${formatNumber(result?.changed ?? 0)} ${result?.changed === 1 ? 'copy' : 'copies'}?`}
        message="Each change is recorded in the copy's history. Copies that can't be changed are left as they are."
        confirmText="Apply"
        confirmStyle="primary"
      />
    </div>
  );
}
