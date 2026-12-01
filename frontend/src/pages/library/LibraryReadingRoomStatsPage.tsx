/**
 * LibraryReadingRoomStatsPage — reading-room statistics for a period.
 *
 * Route: /organizations/:orgId/library/requests/statistics
 *
 * The SAA/ACRL-RBMS standard measures, counted from the sign-in register and
 * the hand-outs: user days, user hours, checkouts, usage hours, unique users
 * (internal and external, by patron category), registered and new users, by
 * month and location, with the most used records. Takes
 * library.circulation.view.
 */
import { useId, useState, type ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { ArrowLeft, BarChart3 } from 'lucide-react';
import { getReadingRoomStatistics, type ReadingRoomStatistics } from '../../lib/api/library';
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

// Rounded to two places by the API.
const hours = (h: number) => formatNumber(h);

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

function Report({ orgId, stats }: { orgId: string; stats: ReadingRoomStatistics }) {
  const t = stats.totals;
  return (
    <>
      <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 mb-6">
        <Measure
          label="User days"
          value={formatNumber(t.user_days)}
          note={[
            `On ${formatNumber(t.days_open)} ${t.days_open === 1 ? 'day' : 'days'}`,
            t.user_days_per_user !== null && `${formatNumber(t.user_days_per_user)} per user`,
          ].filter(Boolean).join('; ')}
        />
        <Measure
          label="User hours"
          value={hours(t.user_hours)}
          note={[
            `From ${formatNumber(t.sign_ins)} ${t.sign_ins === 1 ? 'sign-in' : 'sign-ins'}`,
            t.average_visit_minutes !== null && `${formatNumber(t.average_visit_minutes)} minutes a visit on average`,
            t.still_signed_in > 0 && `${formatNumber(t.still_signed_in)} still signed in, not counted`,
          ].filter(Boolean).join('; ')}
        />
        <Measure
          label="Checkouts"
          value={formatNumber(t.checkouts)}
          note={t.checkouts_per_user_day !== null ? `${formatNumber(t.checkouts_per_user_day)} per user day` : undefined}
        />
        <Measure
          label="Usage hours"
          value={hours(t.usage_hours)}
          note={[
            t.average_use_minutes !== null && `${formatNumber(t.average_use_minutes)} minutes on average`,
            t.still_out > 0 && `${formatNumber(t.still_out)} still out, not counted`,
          ].filter(Boolean).join('; ') || undefined}
        />
        <Measure
          label="Unique users"
          value={formatNumber(t.unique_users)}
          note={`${formatNumber(t.internal_users)} internal, ${formatNumber(t.external_users)} external`}
        />
        <Measure
          label="Registered users"
          value={formatNumber(t.registered_users)}
          note={`${formatNumber(t.new_registrations)} new; ${formatNumber(t.returning_users)} returning ${t.returning_users === 1 ? 'user' : 'users'}`}
        />
        <Measure
          label="Requests placed"
          value={formatNumber(t.requests_placed)}
          note={`${formatNumber(t.requests_finished)} finished, ${formatNumber(t.requests_cancelled)} cancelled`}
        />
        <Measure
          label="User days per day open"
          value={t.user_days_per_day_open !== null ? formatNumber(t.user_days_per_day_open) : '—'}
        />
      </dl>

      {t.user_days === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center mb-6">
          <h2 className="text-lg font-medium text-forest">No one signed in or was handed anything in this period</h2>
        </div>
      ) : (
        <>
          <Section title="By month">
            <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
              <table className="w-full">
                <thead className="bg-stone/50">
                  <tr>
                    <th scope="col" className={th}>Month</th>
                    <th scope="col" className={thNum}>User days</th>
                    <th scope="col" className={thNum}>User hours</th>
                    <th scope="col" className={thNum}>Checkouts</th>
                    <th scope="col" className={thNum}>Usage hours</th>
                    <th scope="col" className={thNum}>Unique users</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-lichen">
                  {stats.by_month.map((m) => (
                    <tr key={m.month}>
                      <th scope="row" className={`${td} font-normal text-left`}>{formatMonth(m.month)}</th>
                      <td className={tdNum}>{formatNumber(m.user_days)}</td>
                      <td className={tdNum}>{hours(m.user_hours)}</td>
                      <td className={tdNum}>{formatNumber(m.checkouts)}</td>
                      <td className={tdNum}>{hours(m.usage_hours)}</td>
                      <td className={tdNum}>{formatNumber(m.unique_users)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>

          <Section title="By patron category">
            <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
              <table className="w-full">
                <thead className="bg-stone/50">
                  <tr>
                    <th scope="col" className={th}>Category</th>
                    <th scope="col" className={th}>Counted as</th>
                    <th scope="col" className={thNum}>Unique users</th>
                    <th scope="col" className={thNum}>User days</th>
                    <th scope="col" className={thNum}>User hours</th>
                    <th scope="col" className={thNum}>Checkouts</th>
                    <th scope="col" className={thNum}>Usage hours</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-lichen">
                  {stats.by_category.map((c) => (
                    <tr key={c.category_id ?? (c.patron_deleted ? 'deleted' : 'none')}>
                      <th scope="row" className={`${td} font-normal text-left`}>
                        {c.patron_deleted ? 'Deleted patrons' : c.category_name ?? 'No category'}
                      </th>
                      <td className={td}>{userKind(c.associated)}</td>
                      <td className={tdNum}>{formatNumber(c.unique_users)}</td>
                      <td className={tdNum}>{formatNumber(c.user_days)}</td>
                      <td className={tdNum}>{hours(c.user_hours)}</td>
                      <td className={tdNum}>{formatNumber(c.checkouts)}</td>
                      <td className={tdNum}>{hours(c.usage_hours)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>

          <div className="grid gap-6 lg:grid-cols-2">
            <Section title="Checkouts by location">
              {stats.by_location.length === 0 ? <p className="text-sm text-archive">Nothing was handed out.</p> : (
              <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
                <table className="w-full">
                  <thead className="bg-stone/50">
                    <tr>
                      <th scope="col" className={th}>Where the copy is shelved</th>
                      <th scope="col" className={thNum}>Checkouts</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-lichen">
                    {stats.by_location.map((l) => (
                      <tr key={l.location_id ?? (l.copy_deleted ? 'deleted' : 'none')}>
                        <th scope="row" className={`${td} font-normal text-left`}>
                          {l.copy_deleted ? 'Deleted copies' : l.location_path ?? 'No location'}
                        </th>
                        <td className={tdNum}>{formatNumber(l.checkouts)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              )}
            </Section>

            <Section title="Most used">
              {stats.most_used.length === 0 ? <p className="text-sm text-archive">Nothing was handed out.</p> : (
              <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
                <table className="w-full">
                  <thead className="bg-stone/50">
                    <tr>
                      <th scope="col" className={th}>Record</th>
                      <th scope="col" className={thNum}>Checkouts</th>
                      <th scope="col" className={thNum}>Users</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-lichen">
                    {stats.most_used.map((r) => (
                      <tr key={r.bib_record_id}>
                        <th scope="row" className={`${td} font-normal text-left`}>
                          <Link to={`/organizations/${orgId}/library/${r.bib_record_id}`} className={`text-bark hover:text-copper-dark rounded ${focusRing}`}>
                            {r.title}
                          </Link>
                        </th>
                        <td className={tdNum}>{formatNumber(r.checkouts)}</td>
                        <td className={tdNum}>{formatNumber(r.unique_users)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              )}
            </Section>
          </div>
        </>
      )}
    </>
  );
}

export default function LibraryReadingRoomStatsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const uid = useId();
  const [preset, setPreset] = useState<Preset>('this-month');
  const [custom, setCustom] = useState(() => monthOf(today()));
  const period = preset === 'custom' ? custom : periodOf(preset);
  const valid = !!period.start && !!period.end && period.start <= period.end;

  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ['library-reading-room-stats', orgId, period.start, period.end],
    queryFn: () => getReadingRoomStatistics(orgId!, period.start, period.end),
    enabled: !!orgId && valid,
    placeholderData: keepPreviousData,
  });

  if (!orgId) return null;
  const announcement = data && !isFetching
    ? `Statistics from ${formatDayShort(data.start)} to ${formatDayShort(data.end)}: ${formatNumber(data.totals.user_days)} user days, ${formatNumber(data.totals.checkouts)} checkouts.`
    : '';

  return (
    <div className="max-w-6xl mx-auto">
      <Link to={`/organizations/${orgId}/library/requests`} className={`inline-flex items-center gap-1 text-sm text-bark hover:text-copper-dark mb-3 rounded ${focusRing}`}>
        <ArrowLeft size={16} aria-hidden="true" />
        Reading room
      </Link>
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex items-center gap-4 min-w-0 mb-3">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true">
            <BarChart3 size={28} className="text-bark" />
          </div>
          <div>
            <h1 className="text-2xl font-semibold text-ink">Reading-room statistics</h1>
            <p className="text-sm text-archive mt-0.5">
              {data ? `${formatDayShort(data.start)} to ${formatDayShort(data.end)}` : 'Loading…'}
            </p>
          </div>
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Counted as the SAA/ACRL-RBMS standard measures for archives and special collections count them, from the{' '}
          <Link to={`/organizations/${orgId}/library/visits`} className={`text-bark hover:text-copper-dark underline rounded ${focusRing}`}>
            sign-in register
          </Link>{' '}
          and each time a copy was handed to a researcher. A user day is one patron on one day; a checkout is one hand-out.
          {data && ` Days run midnight to midnight, ${data.timezone} time.`}
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>

      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6 grid gap-4 sm:grid-cols-3">
        <div>
          <label htmlFor={`${uid}-preset`} className="block text-sm font-medium text-ink mb-1">Period</label>
          <select id={`${uid}-preset`} value={preset} onChange={(e) => setPreset(e.target.value as Preset)} className={fieldClass}>
            {PRESETS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
          </select>
        </div>
        {preset === 'custom' && (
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
        )}
      </div>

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
        A patron is counted for a day if they signed in or were handed something. User hours run from signing in to
        signing out, within the day the visit began; someone still signed in is not in them, nor a copy still out in the
        usage hours. Registered users leave out patrons blocked for the whole period, as the standard does. Users are
        counted in their patron category as it is now; a deleted patron’s requests and visits each count as one user.
      </p>
    </div>
  );
}
