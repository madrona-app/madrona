import { useId, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { FileUp } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  previewMarcImport,
  recordTypeLabel,
  runMarcImport,
  type MarcDuplicates,
  type MarcImportResult,
  type MarcPreview,
} from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

function Notices({ title, items, tone }: { title: string; items: string[]; tone: 'error' | 'warning' }) {
  if (items.length === 0) return null;
  const cls = tone === 'error'
    ? 'text-semantic-error bg-semantic-error/10'
    : 'text-semantic-warning bg-semantic-warning/10';
  return (
    <div className={`text-sm rounded p-3 ${cls}`}>
      <p className="font-medium">{title}</p>
      <ul className="list-disc ml-5">
        {items.slice(0, 50).map((m) => <li key={m}>{m}</li>)}
        {items.length > 50 && <li>and {formatNumber(items.length - 50)} more</li>}
      </ul>
    </div>
  );
}

/** Upload MARC records, see what an import would do, then import. */
export default function LibraryImportPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const id = useId();
  const fileRef = useRef<HTMLInputElement>(null);
  const resultRef = useRef<HTMLHeadingElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [duplicates, setDuplicates] = useState<MarcDuplicates>('skip');
  const [preview, setPreview] = useState<MarcPreview | null>(null);
  const [result, setResult] = useState<MarcImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  const focusResult = () => requestAnimationFrame(() => resultRef.current?.focus());
  const toImport = preview ? (duplicates === 'skip' ? preview.new : preview.total) : 0;

  const doPreview = async () => {
    if (!file || !orgId) {
      setError('Choose a MARC file first.');
      fileRef.current?.focus();
      return;
    }
    setBusy(true);
    setError('');
    setResult(null);
    setStatus('Reading the records');
    try {
      const r = await previewMarcImport(orgId, file, duplicates);
      setPreview(r);
      setStatus(`Preview ready: ${plural(r.total, 'record', 'records')}, ${plural(r.duplicates, 'possible duplicate', 'possible duplicates')}.`);
      focusResult();
    } catch (e) {
      const m = getFriendlyErrorMessage(e);
      setError(m);
      setStatus(m);
    } finally {
      setBusy(false);
    }
  };

  const doImport = async () => {
    if (!file || !orgId) return;
    setBusy(true);
    setError('');
    setStatus('Importing');
    try {
      const r = await runMarcImport(orgId, file, duplicates);
      setResult(r);
      setPreview(null);
      setStatus(`Imported ${plural(r.created, 'record', 'records')}.`);
      focusResult();
    } catch (e) {
      const m = getFriendlyErrorMessage(e);
      setError(m);
      setStatus(m);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-ink flex items-center gap-2">
          <FileUp size={22} aria-hidden="true" className="text-bark" />
          Import MARC records
        </h1>
        <p className="text-sm text-archive mt-1">
          Adds library records from a MARC 21 file (.mrc, in UTF-8 or MARC-8) or MARCXML, with their names, subjects,
          holdings and items. Names and subjects are matched to the library&apos;s own headings, by Library of Congress
          identifier and then by heading; the rest are added. You see the records before anything is created.
        </p>
      </div>
      <div role="status" aria-live="polite" className="sr-only">{status}</div>

      <form onSubmit={(e) => { e.preventDefault(); void doPreview(); }} className="space-y-4">
        <div>
          <label htmlFor={`${id}-file`} className="block text-sm font-medium text-ink mb-1">MARC file</label>
          <input
            ref={fileRef}
            id={`${id}-file`}
            type="file"
            accept=".mrc,.marc,.dat,.xml,application/marc,application/xml,text/xml"
            aria-describedby={error ? `${id}-err` : `${id}-file-hint`}
            aria-invalid={!!error && !file}
            onChange={(e) => { setFile(e.target.files?.[0] ?? null); setPreview(null); setResult(null); setError(''); }}
            className="block text-sm text-ink file:mr-3 file:btn-secondary"
          />
          <p id={`${id}-file-hint`} className="text-xs text-archive mt-1">Up to 5,000 records and 30 MB in one file.</p>
        </div>
        <fieldset>
          <legend className="text-sm font-medium text-ink mb-1">Records the library may already have</legend>
          <p className="text-xs text-archive mb-2">The same ISBN, LCCN or OCLC number as a record already here, or earlier in the file.</p>
          <div className="space-y-1">
            {([['skip', 'Leave them out'], ['create', 'Import them anyway']] as const).map(([value, label]) => (
              <div key={value} className="flex items-center gap-2">
                <input
                  type="radio"
                  id={`${id}-dup-${value}`}
                  name={`${id}-dup`}
                  value={value}
                  checked={duplicates === value}
                  onChange={() => setDuplicates(value)}
                  className="h-4 w-4"
                />
                <label htmlFor={`${id}-dup-${value}`} className="text-sm text-ink">{label}</label>
              </div>
            ))}
          </div>
        </fieldset>
        {error && <p id={`${id}-err`} role="alert" className="text-sm text-semantic-error">{error}</p>}
        <button type="submit" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} disabled={busy}>
          {busy && !preview ? 'Reading…' : 'Preview import'}
        </button>
      </form>

      {preview && (
        <section aria-labelledby={`${id}-preview`} className="space-y-3">
          <h2 ref={resultRef} tabIndex={-1} id={`${id}-preview`} className="text-lg font-semibold text-ink focus-visible:outline-none">
            Preview: {plural(preview.total, 'record', 'records')}
          </h2>
          <p className="text-sm text-ink">
            {Object.entries(preview.by_type).map(([k, v]) => `${formatNumber(v)} ${recordTypeLabel(k).toLowerCase()}`).join(', ')}.
            {' '}{preview.duplicates > 0
              ? `${plural(preview.duplicates, 'looks', 'look')} like ${preview.duplicates === 1 ? 'a record' : 'records'} the library already has.`
              : 'None looks like a record the library already has.'}
          </p>
          <Notices title="Records that could not be read" items={preview.errors} tone="error" />
          <Notices title="About the whole file" items={preview.warnings ?? []} tone="warning" />
          {preview.unknown_locations.length > 0 && (
            <Notices
              title="Location codes with no matching shelving location (kept in the holding's shelving notes)"
              items={preview.unknown_locations}
              tone="warning"
            />
          )}
          <button type="button" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} disabled={busy || toImport === 0} onClick={() => void doImport()}>
            {busy ? 'Importing…' : `Import ${plural(toImport, 'record', 'records')}`}
          </button>
          {/* Focusable so keyboard users can scroll a wide table (axe scrollable-region-focusable). */}
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
          <div className="overflow-x-auto" role="region" aria-labelledby={`${id}-cap`} tabIndex={0}>
            <table className="w-full text-sm border border-lichen rounded-lg">
              <caption id={`${id}-cap`} className="text-left text-sm font-medium text-ink mb-1">
                Records in the file{preview.total > preview.records.length ? ` (first ${formatNumber(preview.records.length)})` : ''}
              </caption>
              <thead className="bg-stone/50">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Record</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Title</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Type</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Items</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Notes</th>
                </tr>
              </thead>
              <tbody>
                {preview.records.map((r) => (
                  <tr key={r.index} className="border-t border-lichen align-top">
                    <td className="px-3 py-2 text-archive">{r.index}</td>
                    <th scope="row" className="px-3 py-2 text-left font-normal text-ink">
                      {r.title}
                      {r.statement_of_responsibility && <div className="text-archive">{r.statement_of_responsibility}</div>}
                    </th>
                    <td className="px-3 py-2 text-ink">{recordTypeLabel(r.record_type)}</td>
                    <td className="px-3 py-2 text-ink">{formatNumber(r.items)}</td>
                    <td className="px-3 py-2 text-ink">
                      {r.duplicate && (
                        <p className={duplicates === 'skip' ? 'text-semantic-warning' : 'text-archive'}>
                          {r.duplicate}{duplicates === 'skip' ? '. Left out.' : '.'}
                        </p>
                      )}
                      {r.warnings.map((w) => <p key={w} className="text-archive">{w}</p>)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {result && (
        <section aria-labelledby={`${id}-done`} className="space-y-3">
          <h2 ref={resultRef} tabIndex={-1} id={`${id}-done`} className="text-lg font-semibold text-ink focus-visible:outline-none">
            Imported {plural(result.created, 'record', 'records')}
          </h2>
          <ul className="text-sm text-ink list-disc ml-5">
            {result.skipped_duplicates > 0 && <li>{plural(result.skipped_duplicates, 'possible duplicate was', 'possible duplicates were')} left out.</li>}
            <li>Names: {formatNumber(result.names_matched)} matched to existing headings, {formatNumber(result.names_added)} added.</li>
            <li>Subjects: {formatNumber(result.subjects_matched)} matched, {formatNumber(result.subjects_added)} added.</li>
            <li>{plural(result.holdings, 'holding', 'holdings')} and {plural(result.items, 'item', 'items')}{result.items_skipped > 0 ? `; ${plural(result.items_skipped, 'item was', 'items were')} left out because the barcode is already in use` : ''}.</li>
            {!!result.copy_notes && <li>{plural(result.copy_notes, 'note', 'notes')} about the library&apos;s copies, staff only where the record said so.</li>}
          </ul>
          <Notices title="Records that could not be read" items={result.errors} tone="error" />
          <Notices title="Warnings" items={result.warnings} tone="warning" />
          <p className="text-sm">
            <Link to={`/organizations/${orgId}/library`} className={`text-bark hover:text-copper-dark underline underline-offset-2 rounded ${focusRing}`}>
              Go to the catalog
            </Link>
          </p>
        </section>
      )}
    </div>
  );
}
