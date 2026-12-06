/**
 * LibraryReportsPage — the library's ready-made reports, and its saved ones.
 *
 * Route: /organizations/:orgId/library/reports (?report=key, or ?saved=id)
 *
 * Choose a report (only those the user may run: copies and records take
 * library.view, loans and patrons library.circulation.view), say what it is
 * for (a period, fixed or moving, a location and those within it, how
 * overdue, which problems), see it, and download it as CSV, Excel, PDF or an
 * accessible web page. On screen it shows the first 500 rows; the files have
 * them all. Once shown, choose its columns and their order, how it is sorted
 * and which rows it keeps; the files say the same. Save it all under a name
 * to run again: saved reports are the library's, for everyone who may run
 * them. Backend: routers/library_reports.py, services/library_reports.py,
 * services/library_report_views.py.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, FileBarChart } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  createLibrarySavedReport,
  deleteLibrarySavedReport,
  downloadLibraryReport,
  getLibraryReport,
  getLibraryReports,
  getLibrarySavedReports,
  getShelvingLocations,
  librarySavedReportsQueryKey,
  updateLibrarySavedReport,
  type LibraryReportDefinition,
  type LibraryReportFormat,
  type LibraryReportKind,
  type LibraryReportParams,
  type LibraryReportPeriod,
  type LibraryReportView,
  type LibrarySavedReport,
  type LibrarySavedReportInput,
} from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import ConfirmDialog from '../../components/ConfirmDialog';
import { useFocusWhenLost } from '../../lib/focusWhenLost';
import ReportViewEditor from '../../components/library/ReportViewEditor';
import { EMPTY_VIEW, tidy } from '../../components/library/reportViews';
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
const PERIODS: { value: LibraryReportPeriod; label: string }[] = [
  { value: 'this_month', label: 'This month' },
  { value: 'last_month', label: 'Last month' },
  { value: 'this_year', label: 'This year' },
  { value: 'last_year', label: 'Last year' },
  { value: 'last_30_days', label: 'The last 30 days' },
  { value: 'last_12_months', label: 'The last 12 months' },
  { value: 'dates', label: 'Choose the dates' },
];

interface Form {
  period: LibraryReportPeriod;
  start: string;
  end: string;
  location: string;
  minDays: string;
  kinds: LibraryReportKind[];
}

function formOf(saved: LibrarySavedReport | null): Form {
  const month = { ...monthOf(today()), end: today() };
  if (!saved) return { period: 'this_month', ...month, location: '', minDays: '', kinds: ['missing', 'lost'] };
  return {
    period: saved.period ?? 'this_month',
    start: saved.start ?? month.start,
    end: saved.end ?? month.end,
    location: saved.location_id ?? '',
    minDays: saved.min_days ? String(saved.min_days) : '',
    kinds: saved.kinds.length ? saved.kinds : ['missing', 'lost'],
  };
}

function asked(def: LibraryReportDefinition, form: Form): LibraryReportParams {
  const out: LibraryReportParams = {};
  if (def.params.includes('period')) {
    if (form.period === 'dates') { out.start = form.start; out.end = form.end; } else out.period = form.period;
  }
  if (def.params.includes('location') && form.location) out.location_id = form.location;
  if (def.params.includes('min_days') && form.minDays.trim()) out.min_days = Number(form.minDays.trim());
  if (def.params.includes('kinds')) out.kinds = form.kinds;
  return out;
}

function savedBody(def: LibraryReportDefinition, form: Form, view: LibraryReportView): LibrarySavedReportInput {
  const body: LibrarySavedReportInput = { view };
  if (def.params.includes('period')) {
    body.period = form.period;
    body.start = form.period === 'dates' ? form.start : null;
    body.end = form.period === 'dates' ? form.end : null;
  }
  if (def.params.includes('location')) body.location_id = form.location || null;
  if (def.params.includes('min_days')) body.min_days = form.minDays.trim() ? Number(form.minDays.trim()) : null;
  if (def.params.includes('kinds')) body.kinds = form.kinds;
  return body;
}

function problem(def: LibraryReportDefinition, form: Form): string {
  if (def.params.includes('period') && form.period === 'dates' && (!form.start || !form.end || form.start > form.end)) {
    return 'Choose a first day on or before the last day.';
  }
  if (def.params.includes('min_days') && form.minDays.trim()) {
    const n = Number(form.minDays.trim());
    if (!/^\d+$/.test(form.minDays.trim()) || n < 1 || n > 3650) return 'Enter a whole number of days, 1 to 3650, or leave it empty.';
  }
  if (def.params.includes('kinds') && form.kinds.length === 0) return 'Choose at least one: missing, lost, damaged or withdrawn.';
  return '';
}

function Report({ orgId, def, saved, onSaved, onDeleted }: {
  orgId: string;
  def: LibraryReportDefinition;
  saved: LibrarySavedReport | null;
  onSaved: (saved: LibrarySavedReport) => void;
  onDeleted: () => void;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const [form, setForm] = useState<Form>(() => formOf(saved));
  const [view, setView] = useState<LibraryReportView>(() => saved?.view ?? EMPTY_VIEW);
  const [customizing, setCustomizing] = useState(false);
  const [running, setRunning] = useState<LibraryReportParams | null>(null);
  const [error, setError] = useState('');
  const [downloading, setDownloading] = useState<LibraryReportFormat | null>(null);
  const [downloadSaid, setDownloadSaid] = useState('');
  const [downloadError, setDownloadError] = useState('');
  const [naming, setNaming] = useState(false);
  // Naming a saved report opens its field in the button's place, and closes again.
  const nameRef = useRef<HTMLInputElement>(null);
  const saveAsRef = useRef<HTMLButtonElement>(null);
  useFocusWhenLost(naming, () => (naming ? nameRef.current : saveAsRef.current));
  const [name, setName] = useState('');
  const [saveSaid, setSaveSaid] = useState('');
  const [saveError, setSaveError] = useState('');
  const [deleting, setDeleting] = useState(false);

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
  const allColumns = report.data?.all_columns?.length ? report.data.all_columns : report.data?.columns ?? [];
  const viewNow = () => (allColumns.length ? tidy(view, allColumns) : { ...view, filters: view.filters.filter((f) => f.value.trim()) });

  const set = (changes: Partial<Form>) => { setForm((f) => ({ ...f, ...changes })); setError(''); };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const wrong = problem(def, form);
    if (wrong) { setError(wrong); return; }
    setRunning({ ...asked(def, form), view: viewNow() });
  };
  const download = async (format: LibraryReportFormat) => {
    const wrong = problem(def, form);
    if (wrong) { setError(wrong); return; }
    if (downloading) return;
    setDownloading(format);
    setDownloadError('');
    setDownloadSaid('Preparing the file');
    try {
      const file = await downloadLibraryReport(orgId, def.key, format, { ...asked(def, form), view: viewNow() });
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
  const save = async (asNew: boolean) => {
    const wrong = problem(def, form);
    if (wrong) { setError(wrong); return; }
    setSaveError('');
    setSaveSaid('');
    try {
      const body = savedBody(def, form, viewNow());
      const done = asNew || !saved
        ? await createLibrarySavedReport(orgId, { ...body, name: name.trim(), report_key: def.key })
        : await updateLibrarySavedReport(orgId, saved.saved_report_id, body);
      await queryClient.invalidateQueries({ queryKey: librarySavedReportsQueryKey(orgId) });
      setNaming(false);
      setSaveSaid(asNew || !saved ? `Saved as ${done.name}.` : `Saved the changes to ${done.name}.`);
      if (asNew || !saved) onSaved(done);
    } catch (err) {
      setSaveError(getFriendlyErrorMessage(err));
    }
  };

  const data = report.data;
  const title = saved ? saved.name : def.title;
  return (
    // min-w-0: a grid column, so a wide table scrolls in its own region instead of widening the page.
    <section aria-labelledby={`${id}-title`} className="space-y-4 min-w-0">
      <div>
        <h2 id={`${id}-title`} className="text-xl font-semibold text-ink">{title}</h2>
        <p className="text-sm text-archive mt-1">
          {saved ? `A saved ${def.title.toLowerCase()} report.` : def.description}
          {saved?.updated_by ? ` Last saved by ${saved.updated_by}.` : ''}
        </p>
      </div>
      <form onSubmit={submit} noValidate aria-label={`What the ${title} report is for`} className="bg-parchment border border-lichen rounded-lg px-6 py-4 space-y-4">
        <div className="grid gap-4 grid-cols-[repeat(auto-fill,minmax(13rem,1fr))]">
          {def.params.includes('period') && (
            <>
              <div>
                <label htmlFor={`${id}-period`} className="block text-sm font-medium text-ink mb-1">Period</label>
                <select id={`${id}-period`} value={form.period} onChange={(e) => set({ period: e.target.value as LibraryReportPeriod })} className={fieldClass}>
                  {PERIODS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
                </select>
              </div>
              {form.period === 'dates' && (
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
        {allColumns.length > 0 && (
          <div className="border-t border-lichen pt-4">
            <button type="button" aria-expanded={customizing} aria-controls={`${id}-view`}
              onClick={() => setCustomizing(!customizing)} className={`text-sm font-medium text-copper-dark hover:text-ink underline rounded ${focusRing}`}>
              {customizing ? 'Hide columns, sorting and filters' : 'Choose columns, sorting and filters'}
            </button>
            {customizing && (
              <div id={`${id}-view`} className="mt-4">
                <ReportViewEditor all={allColumns} view={view} onChange={setView} />
                <p className="text-sm text-archive mt-3">Show the report again to see them; downloads have them too.</p>
              </div>
            )}
          </div>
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
        <div className="flex flex-wrap items-end gap-3 border-t border-lichen pt-4">
          {saved && (
            <button type="button" onClick={() => void save(false)} className={`btn btn-secondary text-sm min-h-[44px] ${focusRing}`}>
              Save the changes
            </button>
          )}
          {naming ? (
            <>
              <div className="min-w-[14rem]">
                <label htmlFor={`${id}-name`} className="block text-sm font-medium text-ink mb-1">Name of the saved report</label>
                <input ref={nameRef} id={`${id}-name`} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} className={fieldClass} />
              </div>
              <button type="button" onClick={() => { if (name.trim()) void save(true); else setSaveError('Give the saved report a name.'); }}
                className={`btn btn-primary text-sm min-h-[44px] ${focusRing}`}>Save</button>
              <button type="button" onClick={() => { setNaming(false); setSaveError(''); }} className={`btn btn-tertiary text-sm min-h-[44px] ${focusRing}`}>Cancel</button>
            </>
          ) : (
            <button ref={saveAsRef} type="button" onClick={() => { setNaming(true); setName(''); setSaveSaid(''); }}
              className={`btn btn-secondary text-sm min-h-[44px] ${focusRing}`}>
              {saved ? 'Save as a new report' : 'Save this report'}
            </button>
          )}
          {saved && (
            <button type="button" onClick={() => setDeleting(true)} className={`btn btn-tertiary text-sm min-h-[44px] ${focusRing}`}>
              Delete this saved report
            </button>
          )}
        </div>
        <p role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">{saveSaid}</p>
        {saveError && <p role="alert" className="text-sm text-semantic-error">{saveError}</p>}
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
      {saved && (
        <ConfirmDialog
          isOpen={deleting}
          onClose={() => setDeleting(false)}
          onConfirm={async () => {
            setDeleting(false);
            try {
              await deleteLibrarySavedReport(orgId, saved.saved_report_id);
              await queryClient.invalidateQueries({ queryKey: librarySavedReportsQueryKey(orgId) });
              onDeleted();
            } catch (err) {
              setSaveError(getFriendlyErrorMessage(err));
            }
          }}
          title={`Delete ${saved.name}?`}
          message="The saved report goes for everyone in the library. The ready-made report stays."
          confirmText="Delete"
          confirmStyle="danger"
        />
      )}
    </section>
  );
}

export default function LibraryReportsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const [params, setParams] = useSearchParams();
  const list = useQuery({ queryKey: ['library-reports', orgId], queryFn: () => getLibraryReports(orgId!), enabled: !!orgId });
  const savedList = useQuery({
    queryKey: librarySavedReportsQueryKey(orgId ?? ''), queryFn: () => getLibrarySavedReports(orgId!), enabled: !!orgId,
  });
  const mine = (list.data?.items ?? []).filter((r) => hasPermission(r.permission));
  const saved = (savedList.data?.items ?? []).filter((s) => mine.some((r) => r.key === s.report_key));
  const chosenSaved = saved.find((s) => s.saved_report_id === params.get('saved')) ?? null;
  const chosen = chosenSaved
    ? mine.find((r) => r.key === chosenSaved.report_key) ?? null
    : mine.find((r) => r.key === params.get('report')) ?? null;
  const base = `/organizations/${orgId}/library`;
  const [said, setSaid] = useState('');

  if (!orgId) return null;
  const item = (key: string, label: string, current: boolean, onClick: () => void) => (
    <li key={key}>
      <button
        type="button"
        onClick={onClick}
        aria-current={current ? 'page' : undefined}
        className={`w-full text-left px-3 py-2 rounded-lg min-h-[44px] ${current ? 'bg-bark/10 text-ink font-medium' : 'text-copper-dark hover:bg-stone/50'} ${focusRing}`}
      >
        {label}
      </button>
    </li>
  );
  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4">
        <div className="flex items-center gap-4 min-w-0 mb-3">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><FileBarChart size={28} className="text-bark" /></div>
          <h1 className="text-2xl font-semibold text-ink">Reports</h1>
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Ready-made reports on the collection, loans and patrons, to read here or download as CSV, Excel, PDF or a web
          page. Choose a report&apos;s columns, sorting and filters, and save it under a name to run again.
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
      <p role="status" aria-live="polite" className="sr-only">{said}</p>

      {list.isLoading ? (
        <div className="flex items-center justify-center min-h-[20vh]"><MadronaLoader label="Loading reports…" /></div>
      ) : list.error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load the reports: {getFriendlyErrorMessage(list.error)}
        </p>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[16rem_1fr]">
          <div className="space-y-4">
            {saved.length > 0 && (
              <nav aria-label="Saved reports">
                <h2 className="text-sm font-semibold text-ink px-3 mb-1">Saved</h2>
                <ul className="space-y-1">
                  {saved.map((s) => item(s.saved_report_id, s.name, chosenSaved?.saved_report_id === s.saved_report_id,
                    () => setParams({ saved: s.saved_report_id })))}
                </ul>
              </nav>
            )}
            <nav aria-label="Reports">
              {saved.length > 0 && <h2 className="text-sm font-semibold text-ink px-3 mb-1">Ready-made</h2>}
              <ul className="space-y-1">
                {mine.map((r) => item(r.key, r.title, !chosenSaved && chosen?.key === r.key, () => setParams({ report: r.key })))}
              </ul>
            </nav>
          </div>
          {chosen ? (
            <Report
              key={chosenSaved ? `saved:${chosenSaved.saved_report_id}` : chosen.key}
              orgId={orgId}
              def={chosen}
              saved={chosenSaved}
              onSaved={(s) => setParams({ saved: s.saved_report_id })}
              onDeleted={() => { setSaid('Deleted the saved report.'); setParams({ report: chosen.key }); }}
            />
          ) : (
            <p className="text-sm text-archive">Choose a report.</p>
          )}
        </div>
      )}
    </div>
  );
}
