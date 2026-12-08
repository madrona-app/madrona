/**
 * IllReportsPage — interlibrary loan's reports: how much libraries borrow and
 * lend, how quickly, and how often they can.
 *
 * Route: /organizations/:orgId/bridge/ill/reports   (?report, start, end, library)
 *
 * Whoever runs interlibrary loan sees every library's; others, their own.
 * Backend: routers/ill_reports.py, services/ill_reports.py.
 */
import { useState, type FormEvent } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { BarChart3 } from 'lucide-react';
import {
  getIllReport, getIllReportFile, getIllReports, illRequestKeys,
  type IllReport, type IllReportColumn, type IllReportQuery, type IllReportRow,
} from '../../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { saveFile } from '../../../lib/saveFile';
import { formatDateMonth, formatDayShort, formatNumber } from '@/lib/formatters';
import { useMyIllLibraries } from '../../../hooks/useMyIllLibraries';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { todayHere } from '../../../components/bridge/illForWhom';
import { Labelled, PageHeader, Section } from '../../../components/bridge/illUi';
import { button, fieldClass } from '../../../components/bridge/illStyles';

function cell(column: IllReportColumn, value: IllReportRow[string] | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  // The month of a year is a day as far as its formatter knows.
  if (column.key === 'month' && /^\d{4}-\d{2}$/.test(String(value))) return formatDateMonth(`${value}-15T12:00:00`);
  if (column.kind === 'date') return formatDayShort(String(value));
  if (column.kind === 'percent') return `${value}%`;
  // A request's number is its name.
  if (typeof value === 'number' && column.key !== 'number') return formatNumber(value);
  return String(value);
}

const counted = (c: IllReportColumn) => (c.kind === 'number' || c.kind === 'percent' || c.kind === 'days') && c.key !== 'number';

function ReportTable({ report }: { report: IllReport }) {
  const side = (c: IllReportColumn) => (counted(c) ? 'text-right tabular-nums' : 'text-left');
  const row = (values: IllReportRow, heading: string) => report.columns.map((c, i) => (i === 0
    ? <th key={c.key} scope="row" className={`py-2 pr-4 min-w-[9rem] text-ink ${heading} ${side(c)}`}>{cell(c, values[c.key])}</th>
    : <td key={c.key} className={`py-2 pr-4 text-ink ${heading} ${side(c)}`}>{cell(c, values[c.key])}</td>));
  return (
    // A table wider than the page is moved along by the keys too.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="overflow-x-auto" tabIndex={0} role="group" aria-label={report.title}>
      <table className="w-full text-sm" aria-label={report.title}>
        <thead>
          <tr className="text-archive border-b border-lichen align-bottom">
            {report.columns.map((c) => <th key={c.key} scope="col" className={`py-2 pr-4 font-medium ${side(c)}`}>{c.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {report.rows.map((r, i) => <tr key={i} className="border-b border-lichen align-top">{row(r, 'font-normal')}</tr>)}
        </tbody>
        {report.totals && <tfoot><tr>{row(report.totals, 'font-semibold')}</tr></tfoot>}
      </table>
    </div>
  );
}

export default function IllReportsPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const [params, setParams] = useSearchParams();
  const { everything, mayActFor } = useMyIllLibraries(orgId);
  const today = todayHere();
  const key = params.get('report') ?? 'libraries';
  // This year, unless it's said.
  const query: IllReportQuery = {
    start: params.get('start') ?? `${today.slice(0, 4)}-01-01`, end: params.get('end') ?? today, library: params.get('library') ?? '',
  };
  const [dates, setDates] = useState({ start: query.start, end: query.end });
  const [wrong, setWrong] = useState('');
  const [saving, setSaving] = useState(false);
  const [said, setSaid] = useState('');

  const reports = useQuery({ queryKey: illRequestKeys.reports(orgId), queryFn: () => getIllReports(orgId), staleTime: Infinity });
  const { data, error, isLoading } = useQuery({
    queryKey: illRequestKeys.report(orgId, key, query), queryFn: () => getIllReport(orgId, key, query),
  });
  const about = reports.data?.items.find((r) => r.key === key);

  const go = (change: Partial<IllReportQuery> & { report?: string }) => {
    setWrong('');
    setSaid('');
    setParams({ report: key, ...Object.fromEntries(Object.entries({ ...query, ...change }).filter(([, v]) => v)) });
  };
  const show = (e: FormEvent) => {
    e.preventDefault();
    if (!dates.start || !dates.end) setWrong('Give the first day and the last.');
    else if (dates.start > dates.end) setWrong('The last day is before the first.');
    else go(dates);
  };
  const download = async () => {
    if (saving) return;
    setSaving(true);
    setWrong('');
    try {
      saveFile(await getIllReportFile(orgId, key, query),
        `interlibrary-loan-${key}-${about?.period === false ? today : `${query.start}-to-${query.end}`}.csv`);
      setSaid('Downloaded.');
    } catch (err) {
      setWrong(getFriendlyErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader icon={BarChart3} title="Loan reports" intro="How much libraries borrow from each other and lend, how quickly, and how often they can." />
      <form onSubmit={show} noValidate aria-label="Choose a report" className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Labelled label="Report">
            {(ids) => (
              <select {...ids} value={key} className={fieldClass} onChange={(e) => go({ report: e.target.value })}>
                {(reports.data?.items ?? []).map((r) => <option key={r.key} value={r.key}>{r.title}</option>)}
              </select>
            )}
          </Labelled>
          {mayActFor.length > 1 && (
            <Labelled label="Library">
              {(ids) => (
                <select {...ids} value={query.library} className={fieldClass} onChange={(e) => go({ library: e.target.value })}>
                  <option value="">{everything ? 'Every library' : 'All of yours'}</option>
                  {mayActFor.map((l) => <option key={l.library_id} value={l.library_id}>{l.name}</option>)}
                </select>
              )}
            </Labelled>
          )}
          {about?.period !== false && (
            <>
              <Labelled label="From">
                {(ids) => <input {...ids} type="date" value={dates.start} className={fieldClass} onChange={(e) => setDates({ ...dates, start: e.target.value })} />}
              </Labelled>
              <Labelled label="To">
                {(ids) => <input {...ids} type="date" value={dates.end} className={fieldClass} onChange={(e) => setDates({ ...dates, end: e.target.value })} />}
              </Labelled>
            </>
          )}
        </div>
        {wrong && <p role="alert" className="text-sm text-semantic-error mt-2">{wrong}</p>}
        <div className="flex flex-wrap items-center gap-3 mt-3">
          {about?.period !== false && <button type="submit" className={button.primary}>Show</button>}
          <button type="button" aria-disabled={saving || undefined} className={button.secondary} onClick={() => void download()}>
            {saving ? 'Preparing…' : 'Download as a spreadsheet'}
          </button>
          <p role="status" className="text-sm text-ink">{said}</p>
        </div>
      </form>
      {isLoading && <MadronaLoader />}
      {error && <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(error)}</p>}
      {data && (
        <Section title={data.title}
          intro={[data.about, data.period && `${formatDayShort(data.start)} to ${formatDayShort(data.end)}.`].filter(Boolean).join(' ')}>
          {data.rows.length === 0 ? <p className="text-sm text-ink">Nothing to report.</p> : <ReportTable report={data} />}
          {data.count > data.rows.length && (
            <p className="text-sm text-ink mt-2">
              The first {formatNumber(data.rows.length)} of {formatNumber(data.count)}. The spreadsheet has them all.
            </p>
          )}
        </Section>
      )}
    </div>
  );
}
