/**
 * LibraryLabelsPage — spine and barcode labels for copies.
 *
 * Route: /organizations/:orgId/library/labels
 *
 * Choose the copies (scan or paste their barcodes, or take those added in a
 * period at a location), what to print (spine labels with the call number
 * broken into lines, or barcode labels in Code 128, Code 39 or Codabar), and
 * the sheet (a common one, or one measured by hand), where on it to start and
 * how many labels a copy. Preview what each label will say and how many
 * sheets it takes, then download the PDF to print. Takes library.view;
 * nothing is changed.
 * Backend: routers/library_labels.py, services/library_labels.py.
 */
import { useId, useState, type FormEvent } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Download, Printer } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  downloadLibraryLabels,
  getLibraryLabelLayouts,
  getShelvingLocations,
  previewLibraryLabels,
  type LibraryLabelsPreview,
  type LibraryLabelsRequest,
  type LibraryLabelSymbology,
} from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';
import { addDays, today } from '../../lib/libraryDates';
import { MEASURES, labelsRequest, type LabelForm } from '../../components/library/labelForm';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const buttonClass = `px-3 py-2 text-sm border border-lichen rounded-lg text-ink hover:bg-lichen/20 disabled:opacity-60 ${focusRing}`;
const SYMBOLOGIES: { value: LibraryLabelSymbology; label: string }[] = [
  { value: 'code128', label: 'Code 128' },
  { value: 'code39', label: 'Code 39' },
  { value: 'codabar', label: 'Codabar' },
];
export default function LibraryLabelsPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const id = useId();
  const [form, setForm] = useState<LabelForm>(() => ({
    kind: 'spine', which: 'barcodes', barcodes: '', start: addDays(today(), -7), end: today(), location: '',
    layout: 'avery-5160', custom: { page: 'letter' }, startAt: '1', perCopy: '1', symbology: 'code128',
    includeCopy: true, includeCode: false, outline: false,
  }));
  const [preview, setPreview] = useState<LibraryLabelsPreview | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<'preview' | 'pdf' | null>(null);
  const [said, setSaid] = useState('');
  const layouts = useQuery({ queryKey: ['library-label-layouts', orgId], queryFn: () => getLibraryLabelLayouts(orgId), enabled: !!orgId });
  const locations = useQuery({ queryKey: ['library-locations', orgId], queryFn: () => getShelvingLocations(orgId), enabled: !!orgId });
  const layout = layouts.data?.items.find((l) => l.key === form.layout);
  const perSheet = form.layout === 'custom'
    ? (Number(form.custom.columns) * Number(form.custom.rows) || undefined) : layout?.per_sheet;

  const set = <K extends keyof LabelForm>(key: K, value: LabelForm[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
    setPreview(null);
  };

  const request = (): LibraryLabelsRequest | null => {
    const r = labelsRequest(form, perSheet);
    if (typeof r === 'string') { setError(r); return null; }
    setError('');
    return r;
  };

  const showPreview = async (e: FormEvent) => {
    e.preventDefault();
    const body = request();
    if (!body) return;
    setBusy('preview');
    try {
      setPreview(await previewLibraryLabels(orgId, body));
    } catch (err) {
      setPreview(null);
      setError(getFriendlyErrorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  const download = async () => {
    const body = request();
    if (!body) return;
    setBusy('pdf');
    setSaid('Preparing the labels');
    try {
      const file = await downloadLibraryLabels(orgId, body);
      const url = URL.createObjectURL(file.blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = file.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setSaid(`Downloaded ${file.filename}.`);
    } catch (err) {
      setSaid('');
      setError(getFriendlyErrorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  const radio = (name: string, value: string, checked: boolean, onChange: () => void, label: string) => (
    <label className="inline-flex items-center gap-2 text-sm text-ink mr-4">
      <input type="radio" name={`${id}-${name}`} value={value} checked={checked} onChange={onChange} />
      {label}
    </label>
  );

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6 min-w-0">
      <div>
        <h1 className="text-xl font-semibold text-ink flex items-center gap-2">
          <Printer size={22} aria-hidden="true" className="text-bark" />
          Labels
        </h1>
        <p className="text-sm text-accessible-gray mt-1">
          Spine labels with the call number broken into lines, and barcode labels, on a sheet of labels.
        </p>
      </div>

      <form onSubmit={showPreview} noValidate className="space-y-6">
        <section aria-labelledby={`${id}-what`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
          <div className="px-6 py-4 border-b border-lichen">
            <h2 id={`${id}-what`} className="text-lg font-semibold text-ink">What to print</h2>
          </div>
          <div className="px-6 py-5 space-y-4">
            <fieldset>
              <legend className="text-sm font-medium text-ink mb-1">Labels</legend>
              {radio('kind', 'spine', form.kind === 'spine', () => set('kind', 'spine'), 'Spine labels')}
              {radio('kind', 'barcode', form.kind === 'barcode', () => set('kind', 'barcode'), 'Barcode labels')}
            </fieldset>
            {form.kind === 'spine' ? (
              <div className="space-y-2">
                <label className="flex items-center gap-2 text-sm text-ink">
                  <input type="checkbox" checked={form.includeCopy} onChange={(e) => set('includeCopy', e.target.checked)} />
                  Volume, year and copy below the call number
                </label>
                <label className="flex items-center gap-2 text-sm text-ink">
                  <input type="checkbox" checked={form.includeCode} onChange={(e) => set('includeCode', e.target.checked)} />
                  The shelving location&apos;s code above it
                </label>
              </div>
            ) : (
              <div className="max-w-xs">
                <label htmlFor={`${id}-symbology`} className="block text-sm font-medium text-ink mb-1">Barcode</label>
                <select id={`${id}-symbology`} value={form.symbology}
                  onChange={(e) => set('symbology', e.target.value as LibraryLabelSymbology)} className={fieldClass}>
                  {SYMBOLOGIES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                </select>
              </div>
            )}
          </div>
        </section>

        <section aria-labelledby={`${id}-which`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
          <div className="px-6 py-4 border-b border-lichen">
            <h2 id={`${id}-which`} className="text-lg font-semibold text-ink">Which copies</h2>
          </div>
          <div className="px-6 py-5 space-y-4">
            <fieldset>
              <legend className="sr-only">Which copies</legend>
              {radio('which', 'barcodes', form.which === 'barcodes', () => set('which', 'barcodes'), 'These barcodes')}
              {radio('which', 'added', form.which === 'added', () => set('which', 'added'), 'Copies added')}
            </fieldset>
            {form.which === 'barcodes' ? (
              <div>
                <label htmlFor={`${id}-barcodes`} className="block text-sm font-medium text-ink mb-1">Barcodes</label>
                <textarea id={`${id}-barcodes`} rows={5} value={form.barcodes}
                  onChange={(e) => set('barcodes', e.target.value)} className={`${fieldClass} font-mono`}
                  aria-describedby={`${id}-barcodes-hint`} />
                <p id={`${id}-barcodes-hint`} className="text-xs text-archive mt-1">
                  One a line, as scanned; the labels come in this order.
                </p>
              </div>
            ) : (
              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <label htmlFor={`${id}-start`} className="block text-sm font-medium text-ink mb-1">Added from</label>
                  <input id={`${id}-start`} type="date" value={form.start} onChange={(e) => set('start', e.target.value)} className={fieldClass} />
                </div>
                <div>
                  <label htmlFor={`${id}-end`} className="block text-sm font-medium text-ink mb-1">To</label>
                  <input id={`${id}-end`} type="date" value={form.end} onChange={(e) => set('end', e.target.value)} className={fieldClass} />
                </div>
                <div>
                  <label htmlFor={`${id}-location`} className="block text-sm font-medium text-ink mb-1">Shelving location</label>
                  <select id={`${id}-location`} value={form.location} onChange={(e) => set('location', e.target.value)} className={fieldClass}>
                    <option value="">Anywhere</option>
                    {(locations.data?.items ?? []).map((l) => <option key={l.location_id} value={l.location_id}>{l.path}</option>)}
                  </select>
                </div>
                <p className="text-xs text-archive sm:col-span-3">In shelf order; withdrawn copies are left out.</p>
              </div>
            )}
          </div>
        </section>

        <section aria-labelledby={`${id}-sheet`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
          <div className="px-6 py-4 border-b border-lichen">
            <h2 id={`${id}-sheet`} className="text-lg font-semibold text-ink">The sheet</h2>
          </div>
          <div className="px-6 py-5 space-y-4">
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="sm:col-span-3">
                <label htmlFor={`${id}-layout`} className="block text-sm font-medium text-ink mb-1">Label sheet</label>
                <select id={`${id}-layout`} value={form.layout} onChange={(e) => set('layout', e.target.value)} className={fieldClass}>
                  {(layouts.data?.items ?? []).map((l) => <option key={l.key} value={l.key}>{l.name}</option>)}
                  <option value="custom">Another sheet: measure it</option>
                </select>
              </div>
              {form.layout === 'custom' && (
                <>
                  <div>
                    <label htmlFor={`${id}-page`} className="block text-sm font-medium text-ink mb-1">Paper</label>
                    <select id={`${id}-page`} value={form.custom.page}
                      onChange={(e) => set('custom', { ...form.custom, page: e.target.value })} className={fieldClass}>
                      <option value="letter">Letter</option>
                      <option value="a4">A4</option>
                    </select>
                  </div>
                  {MEASURES.map(({ key, label }) => (
                    <div key={key}>
                      <label htmlFor={`${id}-${key}`} className="block text-sm font-medium text-ink mb-1">{label}</label>
                      <input id={`${id}-${key}`} inputMode="decimal" value={form.custom[key] ?? ''}
                        onChange={(e) => set('custom', { ...form.custom, [key]: e.target.value })} className={fieldClass} />
                    </div>
                  ))}
                  <p className="text-xs text-archive sm:col-span-3">
                    From the sheet&apos;s top left corner; 1 inch is 25.4 mm. Print with outlines on plain paper first to check.
                  </p>
                </>
              )}
              <div>
                <label htmlFor={`${id}-start-at`} className="block text-sm font-medium text-ink mb-1">Start at label</label>
                <input id={`${id}-start-at`} inputMode="numeric" value={form.startAt}
                  onChange={(e) => set('startAt', e.target.value)} className={fieldClass} aria-describedby={`${id}-start-at-hint`} />
                <p id={`${id}-start-at-hint`} className="text-xs text-archive mt-1">
                  {perSheet ? `1 to ${perSheet}, ` : ''}across then down, to use a sheet already started.
                </p>
              </div>
              <div>
                <label htmlFor={`${id}-per-copy`} className="block text-sm font-medium text-ink mb-1">Labels a copy</label>
                <input id={`${id}-per-copy`} inputMode="numeric" value={form.perCopy}
                  onChange={(e) => set('perCopy', e.target.value)} className={fieldClass} />
              </div>
            </div>
            <label className="flex items-center gap-2 text-sm text-ink">
              <input type="checkbox" checked={form.outline} onChange={(e) => set('outline', e.target.checked)} />
              Draw each label&apos;s outline, to check the sheet on plain paper
            </label>
          </div>
        </section>

        {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" disabled={busy !== null}
            className={`px-4 py-2 bg-bark text-parchment rounded-lg hover:bg-copper-dark disabled:opacity-60 ${focusRing}`}>
            {busy === 'preview' ? 'Working…' : 'Preview'}
          </button>
          <button type="button" onClick={() => void download()} disabled={busy !== null} className={`${buttonClass} inline-flex items-center gap-2`}>
            <Download size={16} aria-hidden="true" />
            Download the labels (PDF)
          </button>
          <span role="status" aria-live="polite" className="text-sm text-ink">{said}</span>
        </div>
      </form>

      {preview && (
        <section aria-labelledby={`${id}-preview`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
          <div className="px-6 py-4 border-b border-lichen">
            <h2 id={`${id}-preview`} className="text-lg font-semibold text-ink">Preview</h2>
          </div>
          <div className="px-6 py-5 space-y-3">
            <p className="text-sm text-ink">
              {formatNumber(preview.count)} {preview.count === 1 ? 'label' : 'labels'} for {formatNumber(preview.labels.length)}{' '}
              {preview.labels.length === 1 ? 'copy' : 'copies'}, on {formatNumber(preview.sheets)}{' '}
              {preview.sheets === 1 ? 'sheet' : 'sheets'} of {formatNumber(preview.layout.per_sheet)}.
            </p>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <caption className="sr-only">What each label will say</caption>
                <thead>
                  <tr className="text-left text-archive border-b border-lichen">
                    <th scope="col" className="py-2 pr-4 font-medium">Barcode</th>
                    <th scope="col" className="py-2 pr-4 font-medium">Title</th>
                    <th scope="col" className="py-2 pr-4 font-medium">{form.kind === 'spine' ? 'Spine' : 'Call number'}</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.labels.map((l) => (
                    <tr key={l.item_id} className="border-b border-lichen/60 align-top">
                      <td className="py-2 pr-4 font-mono">{l.barcode ?? '—'}</td>
                      <td className="py-2 pr-4">{l.title}</td>
                      <td className="py-2 pr-4 font-mono text-xs">
                        {form.kind === 'spine'
                          ? l.spine.map((line, i) => <span key={i} className="block">{line}</span>)
                          : l.call_number}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
