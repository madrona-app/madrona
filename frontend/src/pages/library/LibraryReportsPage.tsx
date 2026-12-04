/**
 * LibraryReportsPage — the library's ready-made reports.
 *
 * Route: /organizations/:orgId/library/reports (?report=key)
 *
 * Choose a report (only those the user may run: copies and records take
 * library.view, loans and patrons library.circulation.view), say what it is
 * for (a period, a location and those within it, how overdue, which
 * problems), see it, and download it as CSV, Excel, PDF or an accessible
 * web page. On screen it shows the first 500 rows; the files have them all.
 * Backend: routers/library_reports.py, services/library_reports.py.
 */
import { useId, useState, type FormEvent } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Download, FileBarChart } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  downloadLibraryReport,
  getLibraryReport,
  getLibraryReports,
  getShelvingLocations,
  type LibraryReportDefinition,
  type LibraryReportFormat,
  type LibraryReportKind,
  type LibraryReportParams,
} from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { monthOf, today } from '../../lib/libraryDates';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const FORMATS: { value: LibraryReportFormat; label: string }[] = [
  { value: 'csv', label: 'CSV' },
  { value: 'excel', label: 'Excel' },
  { value: 'pdf', label: 'PDF' },
  { value: 'html', label: 'Web page' },
];
const KINDS: { value: LibraryReportKind; label: string }[] = [
  { value: 'missing', label: 'Missing' },
  { value: 'lost', label: 'Lost' },
  { value: 'damaged', label: 'Damaged' },
  { value: 'withdrawn', label: 'Withdrawn' },
];

interface Form {
  start: string;
  end: string;
  location: string;
  minDays: string;
  kinds: LibraryReportKind[];
}

function asked(def: LibraryReportDefinition, form: Form): LibraryReportParams {
  const out: LibraryReportParams = {};
  if (def.params.includes('period')) { out.start = form.start; out.end = form.end; }
  if (def.params.includes('location') && form.location) out.location_id = form.location;
  if (def.params.includes('min_days') && form.minDays.trim()) out.min_days = Number(form.minDays.trim());
  if (def.params.includes('kinds')) out.kinds = form.kinds;
  return out;
}

function problem(def: LibraryReportDefinition, form: Form): string {
  if (def.params.includes('period') && (!form.start || !form.end || form.start > form.end)) {
    return 'Choose a first day on or before the last day.';
  }
  if (def.params.includes('min_days') && form.minDays.trim()) {
    const n = Number(form.minDays.trim());
    if (!/^\d+$/.test(form.minDays.trim()) || n < 1 || n > 3650) return 'Enter a whole number of days, 1 to 3650, or leave it empty.';
  }
  if (def.params.includes('kinds') && form.kinds.length === 0) return 'Choose at least one: missing, lost, damaged or withdrawn.';
  return '';
}

function Report({ orgId, def }: { orgId: string; def: LibraryReportDefinition }) {
  const id = useId();
  const [form, setForm] = useState<Form>(() => ({
    ...monthOf(today()), end: today(), location: '', minDays: '', kinds: ['missing', 'lost'],
  }));
  const [running, setRunning] = useState<LibraryReportParams | null>(null);
  const [error, setError] = useState('');
  const [downloading, setDownloading] = useState<LibraryReportFormat | null>(null);
  const [downloadSaid, setDownloadSaid] = useState('');
  const [downloadError, setDownloadError] = useState('');

  const locations = useQuery({
    queryKey: ['library-locations', orgId],
    queryFn: () => getShelvingLocations(orgId),
    enabled: def.params.includes('location'),
  });
  const report = useQuery({
    queryKey: ['library-report', orgId, def.key, running],
    queryFn: () => getLibraryReport(orgId, def.key, running!),
    enabled: running !== null,
    placeholderData: keepPreviousData,
  });

  const set = (changes: Partial<Form>) => { setForm((f) => ({ ...f, ...changes })); setError(''); };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const wrong = problem(def, form);
    if (wrong) { setError(wrong); return; }
    setRunning(asked(def, form));
  };
  const download = async (format: LibraryReportFormat) => {
    const wrong = problem(def, form);
    if (wrong) { setError(wrong); return; }
    if (downloading) return;
    setDownloading(format);
    setDownloadError('');
    setDownloadSaid('Preparing the file');
    try {
      const file = await downloadLibraryReport(orgId, def.key, format, asked(def, form));
      const url = URL.createObjectURL(file.blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = file.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setDownloadSaid(`Downloaded ${file.filename}.`);
    } catch (err) {
      const m = getFriendlyErrorMessage(err);
      setDownloadError(m);
      setDownloadSaid(m);
    } finally {
      setDownloading(null);
    }
  };

  const data = report.data;
  return (
    // min-w-0: a grid column, so a wide table scrolls in its own region instead of widening the page.
    <section aria-labelledby={`${id}-title`} className="space-y-4 min-w-0">
      <div>
        <h2 id={`${id}-title`} className="text-xl font-semibold text-ink">{def.title}</h2>
        <p className="text-sm text-archive mt-1">{def.description}</p>
      </div>
      <form onSubmit={submit} noValidate className="bg-parchment border border-lichen rounded-lg px-6 py-4 space-y-4">
        <div className="grid gap-4 grid-cols-[repeat(auto-fill,minmax(13rem,1fr))]">
          {def.params.includes('period') && (
            <>
              <div>
                <label htmlFor={`${id}-start`} className="block text-sm font-medium text-ink mb-1">From</label>
                <input id={`${id}-start`} type="date" value={form.start} onChange={(e) => set({ start: e.target.value })} className={fieldClass} />
              </div>
              <div>
                <label htmlFor={`${id}-end`} className="block text-sm font-medium text-ink mb-1">To</label>
                <input id={`${id}-end`} type="date" value={form.end} onChange={(e) => set({ end: e.target.value })} className={fieldClass} />
              </div>
            </>
          )}
          {def.params.includes('location') && (
            <div>
              <label htmlFor={`${id}-location`} className="block text-sm font-medium text-ink mb-1">Location</label>
              <select id={`${id}-location`} value={form.location} onChange={(e) => set({ location: e.target.value })} className={fieldClass}>
                <option value="">All locations</option>
                {(locations.data?.items ?? []).map((l) => <option key={l.location_id} value={l.location_id}>{l.path}</option>)}
              </select>
            </div>
          )}
          {def.params.includes('min_days') && (
            <div>
              <label htmlFor={`${id}-days`} className="block text-sm font-medium text-ink mb-1">Overdue at least (days, optional)</label>
              <input id={`${id}-days`} inputMode="numeric" value={form.minDays} onChange={(e) => set({ minDays: e.target.value })} className={fieldClass} />
            </div>
          )}
        </div>
        {def.params.includes('kinds') && (
          <fieldset>
            <legend className="text-sm font-medium text-ink mb-1">Copies that are</legend>
            <div className="flex flex-wrap gap-4">
              {KINDS.map((k) => (
                <div key={k.value} className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    id={`${id}-kind-${k.value}`}
                    checked={form.kinds.includes(k.value)}
                    onChange={(e) => set({ kinds: e.target.checked ? [...form.kinds, k.value] : form.kinds.filter((x) => x !== k.value) })}
                    className="h-4 w-4"
                  />
                  <label htmlFor={`${id}-kind-${k.value}`} className="text-sm text-ink">{k.label}</label>
                </div>
              ))}
            </div>
          </fieldset>
        )}
        {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" className={`btn-primary text-sm min-h-[44px] ${focusRing}`}>Show the report</button>
          <span className="text-sm text-archive">or download it as</span>
          {FORMATS.map((f) => (
            <button
              key={f.value}
              type="button"
              onClick={() => void download(f.value)}
              aria-disabled={downloading !== null || undefined}
              className={`btn btn-tertiary flex items-center gap-2 min-h-[44px] ${focusRing}`}
            >
              <Download size={16} aria-hidden="true" />
              {downloading === f.value ? 'Preparing…' : f.label}
            </button>
          ))}
        </div>
      </form>
      <p role="status" aria-live="polite" className="sr-only">{downloadSaid}</p>
      {downloadError && (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-3 text-sm text-semantic-error">
          Could not download the report: {downloadError}
        </p>
      )}

      {report.isLoading && !data ? (
        <div className="flex items-center justify-center min-h-[10vh]"><MadronaLoader label="Making the report…" /></div>
      ) : report.error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not make the report: {getFriendlyErrorMessage(report.error)}
        </p>
      ) : data ? (
        <div className="space-y-2">
          <p className="text-sm text-ink" role="status" aria-live="polite">
            {data.subtitle}. {formatNumber(data.total)} {data.total === 1 ? 'row' : 'rows'}
            {data.total > data.rows.length ? `; the first ${formatNumber(data.rows.length)} shown, all of them in the files.` : '.'}
          </p>
          {data.rows.length === 0 ? (
            <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
              <h3 className="text-lg font-medium text-forest">Nothing to report</h3>
            </div>
          ) : (
            // Focusable so keyboard users can scroll a wide table (axe scrollable-region-focusable).
            // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
            <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto" role="region" aria-labelledby={`${id}-caption`} tabIndex={0}>
              <table className="w-full text-sm">
                <caption id={`${id}-caption`} className="sr-only">{data.title}: {data.subtitle}</caption>
                <thead className="bg-stone/50">
                  <tr>
                    {data.columns.map((c) => <th key={c.field} scope="col" className="px-3 py-2 text-left font-medium text-ink">{c.label}</th>)}
                  </tr>
                </thead>
                <tbody className="divide-y divide-lichen">
                  {/* Rows have no ids of their own; the order is the report's. */}
                  {data.rows.map((row, i) => (
                    <tr key={i} className="align-top">
                      {data.columns.map((c) => <td key={c.field} className="px-3 py-2 text-ink">{row[c.field] ?? ''}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {data.note && <p className="text-sm text-archive">{data.note}</p>}
        </div>
      ) : null}
    </section>
  );
}

export default function LibraryReportsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const [params, setParams] = useSearchParams();
  const list = useQuery({ queryKey: ['library-reports', orgId], queryFn: () => getLibraryReports(orgId!), enabled: !!orgId });
  const mine = (list.data?.items ?? []).filter((r) => hasPermission(r.permission));
  const chosen = mine.find((r) => r.key === params.get('report')) ?? null;
  const base = `/organizations/${orgId}/library`;

  if (!orgId) return null;
  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4">
        <div className="flex items-center gap-4 min-w-0 mb-3">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><FileBarChart size={28} className="text-bark" /></div>
          <h1 className="text-2xl font-semibold text-ink">Reports</h1>
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Ready-made reports on the collection, loans and patrons, to read here or download as CSV, Excel, PDF or a web
          page.
          {hasPermission('library.circulation.view') && (
            <>
              {' '}The{' '}
              <Link to={`${base}/loans/statistics`} className={`text-copper-dark hover:text-ink underline rounded ${focusRing}`}>circulation statistics</Link>,{' '}
              <Link to={`${base}/requests/statistics`} className={`text-copper-dark hover:text-ink underline rounded ${focusRing}`}>reading-room statistics</Link> and{' '}
              <Link to={`${base}/fines`} className={`text-copper-dark hover:text-ink underline rounded ${focusRing}`}>payments</Link>{' '}
              have pages of their own.
            </>
          )}
        </p>
      </div>

      {list.isLoading ? (
        <div className="flex items-center justify-center min-h-[20vh]"><MadronaLoader label="Loading reports…" /></div>
      ) : list.error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load the reports: {getFriendlyErrorMessage(list.error)}
        </p>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[16rem_1fr]">
          <nav aria-label="Reports">
            <ul className="space-y-1">
              {mine.map((r) => (
                <li key={r.key}>
                  <button
                    type="button"
                    onClick={() => setParams({ report: r.key })}
                    aria-current={chosen?.key === r.key ? 'page' : undefined}
                    className={`w-full text-left px-3 py-2 rounded-lg min-h-[44px] ${chosen?.key === r.key ? 'bg-bark/10 text-ink font-medium' : 'text-copper-dark hover:bg-stone/50'} ${focusRing}`}
                  >
                    {r.title}
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          {chosen ? (
            <Report key={chosen.key} orgId={orgId} def={chosen} />
          ) : (
            <p className="text-sm text-archive">Choose a report.</p>
          )}
        </div>
      )}
    </div>
  );
}
