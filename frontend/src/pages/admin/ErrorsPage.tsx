import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ArrowLeft, Bug, RefreshCw } from 'lucide-react';
import { apiFetch } from '../../lib/apiClient';
import { MadronaLoader } from '../../components/ui/MadronaLoader';

/**
 * Madrona's own error log (backend/app/services/error_log.py): every error
 * in the API, a worker or a browser, grouped by kind. Messages and stacks
 * are shown whole: this page is for platform admins, on the library's own
 * server, and they may name a patron.
 */

interface ErrorGroup {
  fingerprint: string;
  source: string;
  kind: string;
  location: string | null;
  route: string | null;
  method: string | null;
  count: number;
  organizations: number;
  first_seen: string;
  last_seen: string;
  release: string | null;
}

interface ErrorGroups {
  items: ErrorGroup[];
  total: number;
  days: number;
  retention_days: number;
  alerts_to: number;
  page: { limit: number; offset: number; has_more: boolean };
}

interface ErrorOccurrence {
  id: string;
  occurred_at: string;
  source: string;
  kind: string;
  location: string | null;
  route: string | null;
  method: string | null;
  message: string | null;
  stack: string | null;
  release: string | null;
  request_id: string | null;
  user_agent: string | null;
  organization_id: string | null;
  organization_name: string | null;
  user_id: string | null;
  alerted: boolean;
}

interface ErrorOccurrences {
  fingerprint: string;
  items: ErrorOccurrence[];
  total: number;
}

const PAGE_SIZE = 50;

const SOURCES: { key: string; label: string }[] = [
  { key: '', label: 'All' },
  { key: 'api', label: 'Server' },
  { key: 'worker', label: 'Background jobs' },
  { key: 'browser', label: 'Browsers' },
];

const SOURCE_LABEL: Record<string, string> = {
  api: 'Server',
  worker: 'Background job',
  browser: 'Browser',
};

const PERIODS = [1, 7, 30];

function when(iso: string): string {
  const t = new Date(iso);
  return Number.isNaN(t.getTime()) ? iso : t.toLocaleString();
}

function where(e: { source: string; location: string | null; route: string | null; method: string | null }): string {
  const route = e.route ? `${e.method ? `${e.method} ` : ''}${e.route}` : '';
  if (e.source === 'browser') return route || '(no page)';
  return [e.location, route].filter(Boolean).join(' · ') || '—';
}

function Groups() {
  const [, setParams] = useSearchParams();
  const [days, setDays] = useState(7);
  const [source, setSource] = useState('');
  const [offset, setOffset] = useState(0);
  const params = new URLSearchParams({ days: String(days), limit: String(PAGE_SIZE), offset: String(offset) });
  if (source) params.set('source', source);
  const query = useQuery({
    queryKey: ['platform-errors', days, source, offset],
    queryFn: ({ signal }) => apiFetch<ErrorGroups>(`/platform/errors?${params.toString()}`, { signal }),
  });
  const data = query.data;
  const error = query.error ? query.error.message || 'The errors could not be loaded.' : null;

  return (
    <>
      <div className="mb-6 flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <Bug className="w-5 h-5 text-bark" aria-hidden="true" />
            <h1 className="text-lg font-semibold text-ink">Errors</h1>
          </div>
          <p className="text-archive mt-1">
            Every error in Madrona&apos;s server, its background jobs and people&apos;s browsers, kept in its own
            database.
            {data && (
              <>
                {' '}Each is deleted after {data.retention_days} {data.retention_days === 1 ? 'day' : 'days'}.{' '}
                {data.alerts_to > 0
                  ? `The first of each kind in an hour is emailed to ${data.alerts_to} ${data.alerts_to === 1 ? 'address' : 'addresses'}, saying what kind and where, never its message.`
                  : 'No one is emailed about them: set ERROR_ALERT_EMAILS to be.'}
              </>
            )}
          </p>
        </div>
        <button onClick={() => query.refetch()} className="btn-tertiary flex items-center gap-2">
          <RefreshCw className="w-4 h-4" aria-hidden="true" />
          Refresh
        </button>
      </div>

      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="flex flex-wrap gap-1" role="group" aria-label="Where">
          {SOURCES.map(({ key, label }) => (
            <button
              key={key || 'all'}
              aria-pressed={source === key}
              onClick={() => {
                setSource(key);
                setOffset(0);
              }}
              className={`px-3 py-1 rounded-full text-sm font-medium transition-colors ${
                source === key ? 'bg-forest text-parchment' : 'bg-parchment-warm border border-lichen text-ink hover:bg-stone'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <label className="ml-auto flex items-center gap-2 text-sm text-archive">
          In the last
          <select
            value={days}
            onChange={(e) => {
              setDays(Number(e.target.value));
              setOffset(0);
            }}
            className="rounded-md border border-lichen bg-parchment text-ink px-2 py-1"
          >
            {PERIODS.map((d) => (
              <option key={d} value={d}>
                {d === 1 ? 'day' : `${d} days`}
              </option>
            ))}
          </select>
        </label>
      </div>

      {query.isPending ? (
        <div className="py-16 flex justify-center">
          <MadronaLoader />
        </div>
      ) : error ? (
        <div role="alert" className="rounded-md border border-semantic-error/20 bg-semantic-error/10 p-4 text-semantic-error">
          {error}
        </div>
      ) : !data || data.items.length === 0 ? (
        <div className="rounded-md border border-dashed border-lichen p-8 text-center">
          <p className="text-archive">No errors in this period.</p>
        </div>
      ) : (
        <>
          <div className="overflow-x-auto rounded-md border border-lichen bg-parchment-warm">
            <table className="w-full text-sm">
              <thead className="bg-parchment border-b border-lichen text-archive">
                <tr>
                  <th scope="col" className="text-left font-medium px-4 py-2">Error</th>
                  <th scope="col" className="text-left font-medium px-4 py-2">Where</th>
                  <th scope="col" className="text-right font-medium px-4 py-2">Times</th>
                  <th scope="col" className="text-right font-medium px-4 py-2">Organizations</th>
                  <th scope="col" className="text-left font-medium px-4 py-2">Last</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((g) => (
                  <tr key={g.fingerprint} className="border-b border-lichen last:border-b-0 hover:bg-stone/30">
                    <td className="px-4 py-3">
                      <button
                        className="font-medium text-ink underline-offset-2 hover:underline text-left"
                        onClick={() => setParams({ fingerprint: g.fingerprint })}
                      >
                        {g.kind}
                      </button>
                      <div className="text-xs text-archive">{SOURCE_LABEL[g.source] ?? g.source}</div>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-ink break-all">{where(g)}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{g.count}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{g.organizations}</td>
                    <td className="px-4 py-3 text-archive whitespace-nowrap">{when(g.last_seen)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {(offset > 0 || data.page.has_more) && (
            <div className="mt-4 flex items-center justify-between text-sm text-archive">
              <span>
                {offset + 1}–{offset + data.items.length} of {data.total} kinds
              </span>
              <div className="flex gap-2">
                <button className="btn-tertiary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
                  Previous
                </button>
                <button className="btn-tertiary" disabled={!data.page.has_more} onClick={() => setOffset(offset + PAGE_SIZE)}>
                  Next
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </>
  );
}

function Occurrences({ fingerprint }: { fingerprint: string }) {
  const query = useQuery({
    queryKey: ['platform-errors', 'kind', fingerprint],
    queryFn: ({ signal }) =>
      apiFetch<ErrorOccurrences>(`/platform/errors/${encodeURIComponent(fingerprint)}`, { signal }),
  });
  const data = query.data;
  const error = query.error ? query.error.message || 'The error could not be loaded.' : null;
  const first = data?.items[0];

  return (
    <>
      <Link to="/errors" className="mb-4 inline-flex items-center gap-1 text-sm text-archive hover:text-ink">
        <ArrowLeft className="w-4 h-4" aria-hidden="true" />
        All errors
      </Link>
      {query.isPending ? (
        <div className="py-16 flex justify-center">
          <MadronaLoader />
        </div>
      ) : error ? (
        <div role="alert" className="rounded-md border border-semantic-error/20 bg-semantic-error/10 p-4 text-semantic-error">
          {error}
        </div>
      ) : !first || !data ? (
        <div className="rounded-md border border-dashed border-lichen p-8 text-center">
          <p className="text-archive">No errors of this kind are kept: they may have been deleted.</p>
        </div>
      ) : (
        <>
          <h1 className="text-lg font-semibold text-ink">{first.kind}</h1>
          <p className="text-archive mt-1 font-mono text-xs break-all">{where(first)}</p>
          <p className="text-archive mt-1 text-sm">
            {SOURCE_LABEL[first.source] ?? first.source} · {data.total} {data.total === 1 ? 'time' : 'times'}
            {data.total > data.items.length && `, the latest ${data.items.length} shown`}
          </p>
          <ol className="mt-6 space-y-4">
            {data.items.map((o) => (
              <li key={o.id} className="rounded-md border border-lichen bg-parchment-warm p-4">
                <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-archive">
                  <span className="text-ink">{when(o.occurred_at)}</span>
                  {o.organization_name && <span>{o.organization_name}</span>}
                  {o.route && (
                    <span className="font-mono text-xs">
                      {o.method ? `${o.method} ` : ''}
                      {o.route}
                    </span>
                  )}
                  {o.release && <span>Release {o.release}</span>}
                  {o.request_id && <span className="font-mono text-xs">Request {o.request_id}</span>}
                  {o.alerted && <span>Emailed</span>}
                </div>
                {o.message && (
                  <pre className="mt-3 whitespace-pre-wrap break-words text-sm text-ink">{o.message}</pre>
                )}
                {o.stack && (
                  <details className="mt-3">
                    <summary className="cursor-pointer text-sm text-archive">Stack</summary>
                    <pre className="mt-2 overflow-x-auto text-xs text-ink">{o.stack}</pre>
                  </details>
                )}
                {o.user_agent && <p className="mt-2 text-xs text-archive">{o.user_agent}</p>}
              </li>
            ))}
          </ol>
        </>
      )}
    </>
  );
}

export default function ErrorsPage() {
  const [params] = useSearchParams();
  const fingerprint = params.get('fingerprint');
  return (
    <div className="p-8 max-w-7xl mx-auto">
      {fingerprint ? <Occurrences fingerprint={fingerprint} /> : <Groups />}
    </div>
  );
}
