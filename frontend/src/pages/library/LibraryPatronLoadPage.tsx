/**
 * LibraryPatronLoadPage — register patrons, and change those already
 * registered, from a CSV file.
 *
 * Route: /organizations/:orgId/library/patrons/load
 *
 * Choose a file and what to do with patrons it matches by card number,
 * see what loading it would do (and every line that is wrong), then load it.
 * If any line is wrong nothing is loaded. Takes library.patrons.edit.
 * Backend: routers/library_patrons.py, services/library_patron_load.py.
 */
import { useId, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { FileUp } from 'lucide-react';
import { PageHeader } from '../../components/ui/PageHeader';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  previewPatronLoad,
  runPatronLoad,
  type LibraryPatronLoad,
  type PatronLoadExisting,
} from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;
const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

/** "3 to register, 1 to change and 2 already as the file says." */
function loadSummary(p: LibraryPatronLoad, done = false): string {
  const parts = [
    p.create > 0 && `${formatNumber(p.create)} ${done ? 'registered' : 'to register'}`,
    p.update > 0 && `${formatNumber(p.update)} ${done ? 'changed' : 'to change'}`,
    p.unchanged > 0 && `${formatNumber(p.unchanged)} already as the file says`,
    p.skip > 0 && `${formatNumber(p.skip)} already registered, left as they are`,
  ].filter(Boolean) as string[];
  if (parts.length === 0) return 'Nothing to load.';
  const last = parts.pop()!;
  return `${parts.length ? `${parts.join(', ')} and ${last}` : last}.`;
}

export default function LibraryPatronLoadPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const id = useId();
  const fileRef = useRef<HTMLInputElement>(null);
  const resultRef = useRef<HTMLHeadingElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [existing, setExisting] = useState<PatronLoadExisting>('update');
  const [preview, setPreview] = useState<LibraryPatronLoad | null>(null);
  const [result, setResult] = useState<LibraryPatronLoad | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const patrons = `/organizations/${orgId}/library/patrons`;

  const focusResult = () => requestAnimationFrame(() => resultRef.current?.focus());
  const reset = () => { setPreview(null); setResult(null); setError(''); setStatus(''); };
  const toLoad = preview ? preview.create + preview.update : 0;
  const blocked = !!preview && preview.problems_total > 0;

  const doPreview = async () => {
    if (!file || !orgId) {
      setError('Choose a CSV file first.');
      fileRef.current?.focus();
      return;
    }
    setBusy(true);
    setError('');
    setResult(null);
    setStatus('Reading the file');
    try {
      const r = await previewPatronLoad(orgId, file, existing);
      setPreview(r);
      setStatus(r.problems_total > 0
        ? `Preview ready: ${plural(r.problems_total, 'problem', 'problems')} to put right before loading.`
        : `Preview ready: ${loadSummary(r)}`);
      focusResult();
    } catch (e) {
      const m = getFriendlyErrorMessage(e);
      setError(m);
      setStatus(m);
    } finally {
      setBusy(false);
    }
  };

  const doLoad = async () => {
    if (!file || !orgId || blocked) return;
    setBusy(true);
    setError('');
    setStatus('Loading');
    try {
      const r = await runPatronLoad(orgId, file, existing);
      setResult(r);
      setPreview(null);
      setStatus(`Loaded: ${loadSummary(r, true)}`);
      void queryClient.invalidateQueries({ queryKey: ['library-patrons', orgId] });
      focusResult();
    } catch (e) {
      const m = getFriendlyErrorMessage(e);
      setError(m);
      setStatus(m);
    } finally {
      setBusy(false);
    }
  };

  if (!orgId) return null;
  if (!hasPermission('library.patrons.edit')) {
    return (
      <div className="max-w-6xl mx-auto">
        <PageHeader icon={FileUp} title="Load patrons from a file" back={{ to: patrons, label: 'Patrons' }} />
        <p className="text-sm text-ink">Loading patrons takes the permission to change them.</p>
      </div>
    );
  }
  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div>
        <PageHeader
          icon={FileUp}
          title="Load patrons from a file"
          intro="Register many patrons at once, or change them. You see what the file would do before anything changes."
          back={{ to: patrons, label: 'Patrons' }}
        />
        <details className="text-sm text-ink">
          <summary className={`${linkClass} cursor-pointer w-fit`}>What the file needs</summary>
          <div className="space-y-2 mt-2">
            <p>
              A CSV file (from a spreadsheet, save it as &ldquo;CSV UTF-8&rdquo;), with the names of its columns on the
              first line. A file of patrons from Koha, or one downloaded from the Patrons page, loads as it is.
            </p>
            <p>
              <strong>Needed:</strong> Card number, which patrons are matched by, and Family name for a new patron.
            </p>
            <p><strong>Read if there:</strong></p>
            <ul className="list-disc pl-5 space-y-1">
              <li>Given names, Email, Phone, Address, Affiliation, Research topic, Notes</li>
              <li>Category: its code or name</li>
              <li>Registered on, Expires on, Identity checked on, Rules accepted on: YYYY-MM-DD</li>
            </ul>
            <p>
              New patrons are registered from today, for as long as their category says, unless the file gives the days.
            </p>
          </div>
        </details>
      </div>
      <div role="status" aria-live="polite" className="sr-only">{status}</div>

      <form onSubmit={(e) => { e.preventDefault(); void doPreview(); }} className="space-y-4">
        <div>
          <label htmlFor={`${id}-file`} className="block text-sm font-medium text-ink mb-1">CSV file</label>
          <input
            ref={fileRef}
            id={`${id}-file`}
            type="file"
            accept=".csv,.tsv,.txt,text/csv,text/tab-separated-values,text/plain"
            aria-describedby={error ? `${id}-err` : `${id}-file-hint`}
            aria-invalid={!!error && !file}
            onChange={(e) => { setFile(e.target.files?.[0] ?? null); reset(); }}
            className="block text-sm text-ink file:mr-3 file:btn-secondary"
          />
          <p id={`${id}-file-hint`} className="text-xs text-archive mt-1">
            Up to 20,000 patrons and 10 MB, the cells separated by commas, semicolons or tabs.
          </p>
        </div>
        <fieldset>
          <legend className="text-sm font-medium text-ink mb-1">Patrons already registered with the same card number</legend>
          <div className="space-y-1">
            {([
              ['update', 'Change them by the cells filled in (empty cells leave them as they are)'],
              ['skip', 'Leave them as they are'],
            ] as const).map(([value, label]) => (
              <div key={value} className="flex items-center gap-2">
                <input
                  type="radio"
                  id={`${id}-existing-${value}`}
                  name={`${id}-existing`}
                  value={value}
                  checked={existing === value}
                  onChange={() => { setExisting(value); reset(); }}
                  className="h-4 w-4"
                />
                <label htmlFor={`${id}-existing-${value}`} className="text-sm text-ink">{label}</label>
              </div>
            ))}
          </div>
        </fieldset>
        {error && <p id={`${id}-err`} role="alert" className="text-sm text-semantic-error">{error}</p>}
        <button type="submit" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} disabled={busy}>
          {busy && !preview ? 'Reading…' : 'Preview'}
        </button>
      </form>

      {preview && (
        <section aria-labelledby={`${id}-preview`} className="space-y-3">
          <h2 ref={resultRef} tabIndex={-1} id={`${id}-preview`} className="text-lg font-semibold text-ink focus-visible:outline-none">
            Preview: {plural(preview.rows, 'patron', 'patrons')} in the file
          </h2>
          <p className="text-sm text-ink">{loadSummary(preview)}</p>
          {preview.ignored_columns.length > 0 && (
            <p className="text-sm text-archive">Not read: {preview.ignored_columns.join(', ')}.</p>
          )}
          {blocked && (
            <div className="text-sm rounded p-3 text-semantic-error bg-semantic-error/10">
              <p className="font-medium">
                {plural(preview.problems_total, 'problem', 'problems')} to put right in the file before it can be loaded
              </p>
              <ul className="list-disc ml-5">
                {preview.problems.map((p) => <li key={`${p.line}-${p.message}`}>Line {formatNumber(p.line)}: {p.message}</li>)}
                {preview.problems_total > preview.problems.length && (
                  <li>and {formatNumber(preview.problems_total - preview.problems.length)} more</li>
                )}
              </ul>
            </div>
          )}
          {!blocked && (
            <button type="button" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} disabled={busy || toLoad === 0} onClick={() => void doLoad()}>
              {busy ? 'Loading…' : `Load ${plural(toLoad, 'patron', 'patrons')}`}
            </button>
          )}
          {preview.changes.length > 0 && (
            // Focusable so keyboard users can scroll a wide table (axe scrollable-region-focusable).
            // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
            <div className="overflow-x-auto" role="region" aria-labelledby={`${id}-cap`} tabIndex={0}>
              <table className="w-full text-sm border border-lichen rounded-lg">
                <caption id={`${id}-cap`} className="text-left text-sm font-medium text-ink mb-1">
                  Patrons to register or change{toLoad > preview.changes.length ? ` (first ${formatNumber(preview.changes.length)})` : ''}
                </caption>
                <thead className="bg-stone/50">
                  <tr>
                    <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Line</th>
                    <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Patron</th>
                    <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Card number</th>
                    <th scope="col" className="px-3 py-2 text-left font-medium text-ink">What</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.changes.map((c) => (
                    <tr key={c.line} className="border-t border-lichen align-top">
                      <td className="px-3 py-2 text-archive">{formatNumber(c.line)}</td>
                      <th scope="row" className="px-3 py-2 text-left font-normal text-ink">{c.name}</th>
                      <td className="px-3 py-2 text-ink">{c.card_number}</td>
                      <td className="px-3 py-2 text-ink">{c.action === 'create' ? 'Register' : `Change: ${c.fields.join(', ')}`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {result && (
        <section aria-labelledby={`${id}-done`} className="space-y-3">
          <h2 ref={resultRef} tabIndex={-1} id={`${id}-done`} className="text-lg font-semibold text-ink focus-visible:outline-none">
            Loaded
          </h2>
          <p className="text-sm text-ink">{loadSummary(result, true)}</p>
          <p className="text-sm"><Link to={patrons} className={linkClass}>Go to the patrons</Link></p>
        </section>
      )}
    </div>
  );
}
