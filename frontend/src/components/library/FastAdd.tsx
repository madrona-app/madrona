/**
 * FastAdd — a brief record at the loan desk for a copy whose barcode no
 * copy has: a title (and, if staff like, the author, kind, call number,
 * location and types). The record is hidden from the public catalog and
 * waits to be catalogued (Library > To catalog); the desk lends the copy at
 * once. Takes library.create. Backend: routers/library_fast_add.py.
 */
import { useId, useState, type FormEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  fastAddLibraryCopy,
  getLibraryTypes,
  getShelvingLocations,
  RECORD_TYPES,
  type LibraryFastAdded,
  type RecordType,
} from '../../lib/api/library';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

interface Props {
  orgId: string;
  barcode: string;
  /** The copy is made: lend it. */
  onAdded: (added: LibraryFastAdded) => Promise<void> | void;
  onCancel: () => void;
}

export default function FastAdd({ orgId, barcode, onAdded, onCancel }: Props) {
  const id = useId();
  const [title, setTitle] = useState('');
  const [author, setAuthor] = useState('');
  const [kind, setKind] = useState<RecordType>('book');
  const [callNumber, setCallNumber] = useState('');
  const [location, setLocation] = useState('');
  const [materialType, setMaterialType] = useState('');
  const [loanType, setLoanType] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const choices = useQuery({
    queryKey: ['library-fast-add-choices', orgId],
    queryFn: async () => {
      const [locations, materialTypes, loanTypes] = await Promise.all([
        getShelvingLocations(orgId), getLibraryTypes(orgId, 'material-types'), getLibraryTypes(orgId, 'loan-types'),
      ]);
      return {
        locations: locations.items.filter((l) => l.is_active !== false).map((l) => ({ id: l.location_id, name: l.path })),
        materialTypes: materialTypes.items.map((t) => ({ id: t.id, name: t.name })),
        loanTypes: loanTypes.items.map((t) => ({ id: t.id, name: t.name })),
      };
    },
    enabled: !!orgId,
  });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!title.trim()) { setError('Give the title, as on the title page or cover.'); return; }
    setError('');
    setSaving(true);
    try {
      const added = await fastAddLibraryCopy(orgId, {
        barcode, title: title.trim(), author: author.trim() || null, record_type: kind,
        call_number: callNumber.trim() || null, location_id: location || null,
        material_type_id: materialType || null, loan_type_id: loanType || null,
      });
      await onAdded(added);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const select = (key: string, label: string, value: string, set: (v: string) => void,
    options: { id: string; name: string }[], none = 'None') => (
    <div>
      <label htmlFor={`${id}-${key}`} className="block text-sm font-medium text-ink mb-1">{label}</label>
      <select id={`${id}-${key}`} value={value} onChange={(e) => set(e.target.value)} className={fieldClass}>
        <option value="">{none}</option>
        {options.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
      </select>
    </div>
  );

  return (
    <section aria-labelledby={`${id}-title`} className="mt-4 p-4 rounded-lg border border-lichen bg-lichen/10 space-y-3">
      <h3 id={`${id}-title`} className="text-base font-semibold text-ink">Add {barcode} quickly</h3>
      <p className="text-sm text-accessible-gray">
        A brief record, hidden from the public catalog until it is catalogued, so the copy can be lent now.
        It waits under To catalog.
      </p>
      <form onSubmit={(e) => void submit(e)} noValidate className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <label htmlFor={`${id}-name`} className="block text-sm font-medium text-ink mb-1">Title</label>
            <input id={`${id}-name`} value={title} onChange={(e) => setTitle(e.target.value)} maxLength={1000}
              className={fieldClass} aria-required="true" />
          </div>
          <div>
            <label htmlFor={`${id}-author`} className="block text-sm font-medium text-ink mb-1">Author</label>
            <input id={`${id}-author`} value={author} onChange={(e) => setAuthor(e.target.value)} maxLength={500} className={fieldClass} />
          </div>
          <div>
            <label htmlFor={`${id}-kind`} className="block text-sm font-medium text-ink mb-1">Kind</label>
            <select id={`${id}-kind`} value={kind} onChange={(e) => setKind(e.target.value as RecordType)} className={fieldClass}>
              {RECORD_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor={`${id}-call`} className="block text-sm font-medium text-ink mb-1">Call number</label>
            <input id={`${id}-call`} value={callNumber} onChange={(e) => setCallNumber(e.target.value)} maxLength={100}
              className={`${fieldClass} font-mono`} />
          </div>
          {select('location', 'Shelving location', location, setLocation, choices.data?.locations ?? [])}
          {select('material', 'Material type', materialType, setMaterialType, choices.data?.materialTypes ?? [])}
          {select('loan', 'Loan type', loanType, setLoanType, choices.data?.loanTypes ?? [])}
        </div>
        {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
        <div className="flex flex-wrap gap-3">
          <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
            {saving ? 'Adding…' : 'Add it and lend it'}
          </button>
          <button type="button" onClick={onCancel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
        </div>
      </form>
    </section>
  );
}
