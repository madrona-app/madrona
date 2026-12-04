/**
 * LibraryCirculationStatsPage — what was lent, renewed and returned in a period.
 *
 * Route: /organizations/:orgId/library/loans/statistics
 *
 * Loans (initial circulation, as IPEDS counts it), renewals, and the two
 * together (total circulation, as the IMLS Public Libraries Survey counts
 * it); returns, lost copies, holds, active borrowers and new registrations;
 * by month, where (the desk, each self-check machine, the catalog), record
 * type, material type, loan type, shelving location and patron category,
 * with the most borrowed titles; and the same figures as a CSV file. Takes
 * library.circulation.view. Backend: services/library_circulation_stats.py.
 */
import { useId, useState, type ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { ArrowLeft, BarChart3, Download } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  downloadCirculationStatistics,
  getCirculationStatistics,
  type CirculationGroup,
  type CirculationStatistics,
} from '../../lib/api/library';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { userKind } from '../../components/library/libraryListKinds';
import { formatMonth, monthOf, today, yearOf } from '../../lib/libraryDates';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const th = 'px-4 py-3 text-left text-sm font-medium text-ink';
const thNum = 'px-4 py-3 text-right text-sm font-medium text-ink';
const td = 'px-4 py-3 text-ink';
const tdNum = 'px-4 py-3 text-ink text-right tabular-nums';

type Preset = 'this-month' | 'last-month' | 'this-year' | 'last-year' | 'custom';
const PRESETS: { value: Preset; label: string }[] = [
  { value: 'this-month', label: 'This month' },
  { value: 'last-month', label: 'Last month' },
  { value: 'this-year', label: 'This year' },
  { value: 'last-year', label: 'Last year' },
  { value: 'custom', label: 'Choose dates' },
];

function periodOf(preset: Exclude<Preset, 'custom'>): { start: string; end: string } {
  const now = today();
  if (preset === 'last-month') return monthOf(now, -1);
  if (preset === 'this-year') return yearOf(now);
  if (preset === 'last-year') return yearOf(now, -1);
  return monthOf(now);
}

const n = (value: number) => formatNumber(value);
const plural = (value: number, one: string, many: string) => `${n(value)} ${value === 1 ? one : many}`;

function Measure({ label, value, note }: { label: string; value: ReactNode; note?: ReactNode }) {
  return (
    <div className="bg-parchment border border-lichen rounded-lg px-4 py-3">
      <dt className="text-sm text-archive">{label}</dt>
      <dd className="text-2xl font-semibold text-ink tabular-nums">{value}</dd>
      {note && <dd className="text-sm text-archive">{note}</dd>}
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="mb-6">
      <h2 id={id} className="text-lg font-medium text-ink mb-2">{title}</h2>
      {children}
    </section>
  );
}

function Groups({ title, heading, groups, label = (g) => g.label, extra }: {
  title: string;
  heading: string;
  groups: CirculationGroup[];
  label?: (g: CirculationGroup) => ReactNode;
  extra?: { heading: string; cell: (g: CirculationGroup) => ReactNode };
}) {
  return (
    <Section title={title}>
      {groups.length === 0 ? <p className="text-sm text-archive">Nothing was lent or renewed.</p> : (
        // Focusable so keyboard users can scroll a wide table (axe scrollable-region-focusable).
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto" role="region" aria-label={`${title}, table`} tabIndex={0}>
          <table className="w-full">
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className={th}>{heading}</th>
                {extra && <th scope="col" className={th}>{extra.heading}</th>}
                <th scope="col" className={thNum}>Loans</th>
                <th scope="col" className={thNum}>Renewals</th>
                <th scope="col" className={thNum}>Circulation</th>
                <th scope="col" className={thNum}>Borrowers</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {groups.map((g) => (
                <tr key={`${g.id ?? g.month ?? g.record_type ?? ''}|${g.label}`}>
                  <th scope="row" className={`${td} font-normal text-left`}>{label(g)}</th>
                  {extra && <td className={td}>{extra.cell(g)}</td>}
                  <td className={tdNum}>{n(g.loans)}</td>
                  <td className={tdNum}>{n(g.renewals)}</td>
                  <td className={tdNum}>{n(g.circulation)}</td>
                  <td className={tdNum}>{n(g.active_borrowers)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

function Report({ orgId, stats }: { orgId: string; stats: CirculationStatistics }) {
  const t = stats.totals;
  const quiet = t.circulation === 0 && t.returns === 0 && t.declared_lost === 0 && t.found === 0;
  return (
    <>
      <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 mb-6">
        <Measure label="Circulation" value={n(t.circulation)} note="Loans and renewals" />
        <Measure label="Loans" value={n(t.loans)} note="Renewals left out" />
        <Measure label="Renewals" value={n(t.renewals)} />
        <Measure label="Active borrowers" value={n(t.active_borrowers)} note="Each patron who borrowed or renewed, once" />
        <Measure
          label="Returns"
          value={n(t.returns)}
          note={t.returned_late > 0 ? `${n(t.returned_late)} after their due date` : 'None after its due date'}
        />
        <Measure
          label="Declared lost"
          value={n(t.declared_lost)}
          note={[
            t.declared_lost_automatically > 0 && `${n(t.declared_lost_automatically)} automatically`,
            `${n(t.found)} lost ${t.found === 1 ? 'copy' : 'copies'} found`,
          ].filter(Boolean).join('; ')}
        />
        <Measure
          label="Holds placed"
          value={n(t.holds_placed)}
          note={`${n(t.holds_filled)} filled, ${n(t.holds_cancelled)} cancelled, ${n(t.holds_expired)} expired`}
        />
        <Measure label="New registrations" value={n(t.new_registrations)} />
      </dl>

      {quiet ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center mb-6">
          <h2 className="text-lg font-medium text-forest">Nothing was lent, renewed or returned in this period</h2>
        </div>
      ) : (
        <>
          <Groups title="By month" heading="Month" groups={stats.by_month} label={(g) => formatMonth(g.month ?? g.label)} />

          <Section title="By where">
            {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
            <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto" role="region" aria-label="By where, table" tabIndex={0}>
              <table className="w-full">
                <thead className="bg-stone/50">
                  <tr>
                    <th scope="col" className={th}>Where</th>
                    <th scope="col" className={thNum}>Loans</th>
                    <th scope="col" className={thNum}>Renewals</th>
                    <th scope="col" className={thNum}>Returns</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-lichen">
                  {stats.by_channel.map((c) => (
                    <tr key={`${c.via}|${c.machine_id ?? ''}`}>
                      <th scope="row" className={`${td} font-normal text-left`}>{c.label}</th>
                      <td className={tdNum}>{n(c.loans)}</td>
                      <td className={tdNum}>{n(c.renewals)}</td>
                      <td className={tdNum}>{n(c.returns)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>

          <div className="grid gap-6 lg:grid-cols-2">
            <Groups title="By record type" heading="Record type" groups={stats.by_record_type} />
            <Groups title="By material type" heading="Material type" groups={stats.by_material_type} />
            <Groups title="By loan type" heading="Loan type" groups={stats.by_loan_type} />
            <Groups title="By shelving location" heading="Where the copy is shelved" groups={stats.by_location} />
          </div>
          <Groups
            title="By patron category"
            heading="Category"
            groups={stats.by_category}
            extra={{ heading: 'Counted as', cell: (g) => userKind(g.associated ?? false) }}
          />

          <Section title="Most borrowed">
            {stats.most_borrowed.length === 0 ? <p className="text-sm text-archive">Nothing was lent.</p> : (
              // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
              <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto" role="region" aria-label="Most borrowed, table" tabIndex={0}>
                <table className="w-full">
                  <thead className="bg-stone/50">
                    <tr>
                      <th scope="col" className={th}>Title</th>
                      <th scope="col" className={thNum}>Loans</th>
                      <th scope="col" className={thNum}>Renewals</th>
                      <th scope="col" className={thNum}>Borrowers</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-lichen">
                    {stats.most_borrowed.map((r) => (
                      <tr key={r.bib_record_id}>
                        <th scope="row" className={`${td} font-normal text-left`}>
                          <Link to={`/organizations/${orgId}/library/${r.bib_record_id}`} className={`text-copper-dark hover:text-ink rounded ${focusRing}`}>
                            {r.title}
                          </Link>
                        </th>
                        <td className={tdNum}>{n(r.loans)}</td>
                        <td className={tdNum}>{n(r.renewals)}</td>
                        <td className={tdNum}>{n(r.active_borrowers)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Section>
        </>
      )}
    </>
  );
}

export default function LibraryCirculationStatsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const uid = useId();
  const [preset, setPreset] = useState<Preset>('this-month');
  const [custom, setCustom] = useState(() => monthOf(today()));
  const [downloading, setDownloading] = useState(false);
  const [downloadSaid, setDownloadSaid] = useState('');
  const [downloadError, setDownloadError] = useState('');
  const period = preset === 'custom' ? custom : periodOf(preset);
  const valid = !!period.start && !!period.end && period.start <= period.end;

  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ['library-circulation-stats', orgId, period.start, period.end],
    queryFn: () => getCirculationStatistics(orgId!, period.start, period.end),
    enabled: !!orgId && valid,
    placeholderData: keepPreviousData,
  });

  const download = async () => {
    if (!orgId || !valid || downloading) return;
    setDownloading(true);
    setDownloadError('');
    setDownloadSaid('Preparing the file');
    try {
      const file = await downloadCirculationStatistics(orgId, period.start, period.end);
      const url = URL.createObjectURL(file.blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = file.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setDownloadSaid(`Downloaded ${file.filename}.`);
    } catch (e) {
      const m = getFriendlyErrorMessage(e);
      setDownloadError(m);
      setDownloadSaid(m);
    } finally {
      setDownloading(false);
    }
  };

  if (!orgId) return null;
  const announcement = data && !isFetching
    ? `Statistics from ${formatDayShort(data.start)} to ${formatDayShort(data.end)}: ${plural(data.totals.loans, 'loan', 'loans')}, ${plural(data.totals.renewals, 'renewal', 'renewals')}.`
    : '';

  return (
    <div className="max-w-6xl mx-auto">
      <Link to={`/organizations/${orgId}/library/loans`} className={`inline-flex items-center gap-1 text-sm text-copper-dark hover:text-ink mb-3 rounded ${focusRing}`}>
        <ArrowLeft size={16} aria-hidden="true" />
        Loans
      </Link>
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex items-center gap-4 min-w-0 mb-3">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true">
            <BarChart3 size={28} className="text-bark" />
          </div>
          <div>
            <h1 className="text-2xl font-semibold text-ink">Circulation statistics</h1>
            <p className="text-sm text-archive mt-0.5">
              {data ? `${formatDayShort(data.start)} to ${formatDayShort(data.end)}` : 'Loading…'}
            </p>
          </div>
        </div>
        <p className="text-sm text-archive leading-relaxed">
          What was lent, renewed and returned. Loans are initial circulation, as the IPEDS Academic Libraries survey
          counts it; with renewals they are total circulation, as the IMLS Public Libraries Survey counts it.
          {data && ` Days run midnight to midnight, ${data.timezone} time.`}
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>
      <p role="status" aria-live="polite" className="sr-only">{downloadSaid}</p>

      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6 grid gap-4 sm:grid-cols-[1fr_1fr_1fr_auto] items-end">
        <div>
          <label htmlFor={`${uid}-preset`} className="block text-sm font-medium text-ink mb-1">Period</label>
          <select id={`${uid}-preset`} value={preset} onChange={(e) => setPreset(e.target.value as Preset)} className={fieldClass}>
            {PRESETS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
          </select>
        </div>
        {preset === 'custom' ? (
          <>
            <div>
              <label htmlFor={`${uid}-start`} className="block text-sm font-medium text-ink mb-1">From</label>
              <input id={`${uid}-start`} type="date" value={custom.start} onChange={(e) => setCustom((c) => ({ ...c, start: e.target.value }))} className={fieldClass} />
            </div>
            <div>
              <label htmlFor={`${uid}-end`} className="block text-sm font-medium text-ink mb-1">To</label>
              <input id={`${uid}-end`} type="date" value={custom.end} onChange={(e) => setCustom((c) => ({ ...c, end: e.target.value }))} className={fieldClass} />
            </div>
          </>
        ) : <div className="hidden sm:block sm:col-span-2" />}
        <button
          type="button"
          onClick={() => void download()}
          aria-disabled={!valid || downloading || undefined}
          className={`btn btn-tertiary flex items-center gap-2 min-h-[44px] ${focusRing}`}
        >
          <Download size={18} aria-hidden="true" />
          {downloading ? 'Preparing…' : 'Download as CSV'}
        </button>
      </div>
      {downloadError && (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-3 mb-4 text-sm text-semantic-error">
          Could not download the statistics: {downloadError}
        </p>
      )}

      {!valid ? (
        <p role="alert" className="text-semantic-error mb-6">Choose a first day on or before the last day.</p>
      ) : isLoading && !data ? (
        <div className="flex items-center justify-center min-h-[20vh]"><MadronaLoader label="Counting…" /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not count: {(error as Error).message}
        </p>
      ) : data ? (
        <Report orgId={orgId} stats={data} />
      ) : null}

      <p className="text-sm text-archive leading-relaxed">
        A loan declared lost is not a return; it is counted among those declared lost. Copies are counted by their
        record type, material type, loan type and shelving location as they are now, and patrons in their category when
        they borrowed. Borrowers are still counted, each once, after loans stop naming them. Renewals are counted from
        when Madrona began recording each one; earlier renewals are not in these figures.
      </p>
    </div>
  );
}
