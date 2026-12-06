/**
 * LibraryPatronReadsPage — the log of staff shown patrons' details: who saw
 * whose, what of them, on what day, and how many times that day.
 *
 * Route: /organizations/:orgId/library/patron-reads   (?patron=… : one patron's)
 *
 * Every screen that shows a patron's details logs it: their record, each
 * part of it, their row in a list, a report naming them. By the day, never
 * the moment. For the library's administrators (library.manage); seeing
 * the log is logged too, and downloading it is logged as patron data
 * downloaded. Backend: routers/library_reads.py, services/library_reads.py.
 */
import { useId, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Download, Eye } from 'lucide-react';
import {
  downloadLibraryPatronReads,
  getLibraryPatronReadStaff,
  getLibraryPatronReads,
  type LibraryPatronReadFilters,
  type PatronReadWhat,
} from '../../lib/api/library';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { READ_WHAT_LABELS, READ_WHATS, keptText, timesText } from '../../components/library/readLogText';

const LIMIT = 100;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;
const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Log({ orgId, patronId }: { orgId: string; patronId: string | null }) {
  const id = useId();
  const [userId, setUserId] = useState('');
  const [what, setWhat] = useState<'' | PatronReadWhat>('');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [offset, setOffset] = useState(0);
  const [said, setSaid] = useState('');
  const [failure, setFailure] = useState('');
  const [downloading, setDownloading] = useState(false);
  const { data: staff } = useQuery({
    queryKey: ['library-patron-read-staff', orgId],
    queryFn: () => getLibraryPatronReadStaff(orgId),
  });
  const chosen = {
    patron_id: patronId ?? undefined,
    user_id: userId || undefined,
    what: what || undefined,
    start: start || undefined,
    end: end || undefined,
  };
  const filters: LibraryPatronReadFilters = { ...chosen, limit: LIMIT, offset };
  const { data, isLoading, error } = useQuery({
    queryKey: ['library-patron-reads', orgId, filters],
    queryFn: () => getLibraryPatronReads(orgId, filters),
    placeholderData: keepPreviousData,
  });
  const rows = data?.items ?? [];
  const total = data?.total ?? 0;
  const reset = () => setOffset(0);
  const filtered = Boolean(userId || what || start || end);

  const downloadFile = async () => {
    if (downloading) return;
    setDownloading(true);
    setFailure('');
    try {
      const file = await downloadLibraryPatronReads(orgId, chosen);
      download(file.blob, file.filename);
      setSaid('Downloaded the log. The download is in the log of patron data shared.');
    } catch (err) {
      setFailure(getFriendlyErrorMessage(err));
    } finally {
      setDownloading(false);
    }
  };

  return (
    <section aria-labelledby={`${id}-title`} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
        <h2 id={`${id}-title`} className="text-lg font-medium text-ink">Who saw what</h2>
        <button type="button" onClick={() => void downloadFile()} aria-disabled={downloading || undefined}
          className={`btn btn-tertiary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
          <Download size={18} aria-hidden="true" />
          {downloading ? 'Downloading…' : 'Download (CSV)'}
        </button>
      </div>
      <div className="text-sm text-archive mb-3 space-y-2">
        <p>
          Newest day first. A day, not a time: a time could be matched to a loan made then, and tell whose it was
          after the loan stops naming them. {keptText(data?.kept_days)}{' '}
          <Link to={`/organizations/${orgId}/library/settings`} className={linkClass}>Settings</Link>
        </p>
      </div>
      {patronId && (
        <p className="text-sm text-ink mb-3">
          One patron&apos;s only.{' '}
          <Link to={`/organizations/${orgId}/library/patron-reads`} className={linkClass}>Everyone&apos;s</Link>
        </p>
      )}
      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && <p role="alert" className="mb-3 text-sm text-semantic-error">{failure}</p>}
      <div role="search" aria-label="Who saw what" className="grid gap-3 sm:grid-cols-4 mb-4">
        <div>
          <label htmlFor={`${id}-who`} className="block text-sm font-medium text-ink mb-1">Staff member</label>
          <select id={`${id}-who`} value={userId} onChange={(e) => { setUserId(e.target.value); reset(); }} className={fieldClass}>
            <option value="">Anyone</option>
            {(staff?.items ?? []).map((s) => <option key={s.user_id} value={s.user_id}>{s.name}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${id}-what`} className="block text-sm font-medium text-ink mb-1">What</label>
          <select id={`${id}-what`} value={what} onChange={(e) => { setWhat(e.target.value as typeof what); reset(); }} className={fieldClass}>
            <option value="">Anything</option>
            {READ_WHATS.map((w) => <option key={w} value={w}>{READ_WHAT_LABELS[w]}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${id}-start`} className="block text-sm font-medium text-ink mb-1">From</label>
          <input id={`${id}-start`} type="date" value={start} onChange={(e) => { setStart(e.target.value); reset(); }} className={fieldClass} />
        </div>
        <div>
          <label htmlFor={`${id}-end`} className="block text-sm font-medium text-ink mb-1">To the end of</label>
          <input id={`${id}-end`} type="date" value={end} onChange={(e) => { setEnd(e.target.value); reset(); }} className={fieldClass} />
        </div>
      </div>
      <p role="status" aria-live="polite" className="sr-only">{data ? `${plural(total, 'entry', 'entries')}.` : ''}</p>
      {isLoading ? (
        <div className="flex justify-center py-8"><MadronaLoader label="Loading the log…" /></div>
      ) : error ? (
        <p role="alert" className="text-sm text-semantic-error">Could not load the log: {getFriendlyErrorMessage(error)}</p>
      ) : rows.length === 0 ? (
        <p className="text-sm text-archive">No one has seen a patron&apos;s details{filtered ? ' that matches' : ' yet'}.</p>
      ) : (
        <>
          {/* Focusable so keyboard users can scroll a wide table (axe scrollable-region-focusable). */}
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
          <div className="overflow-x-auto" role="region" aria-labelledby={`${id}-cap`} tabIndex={0}>
            <table className="w-full text-sm border border-lichen rounded-lg">
              <caption id={`${id}-cap`} className="sr-only">Who saw what, newest day first</caption>
              <thead className="bg-stone/50">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Day</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Staff member</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Patron</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">What</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Times that day</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.read_id} className="border-t border-lichen align-top">
                    <td className="px-3 py-2 text-archive whitespace-nowrap">{formatDayShort(r.day)}</td>
                    <th scope="row" className="px-3 py-2 text-left font-normal text-ink">{r.by ?? 'A deleted user'}</th>
                    <td className="px-3 py-2 text-ink">
                      {r.patron_id && r.patron ? (
                        <Link to={`/organizations/${orgId}/library/patrons/${r.patron_id}`} className={linkClass}>
                          {r.patron}{r.card_number ? ` (${r.card_number})` : ''}
                        </Link>
                      ) : 'A deleted patron'}
                    </td>
                    <td className="px-3 py-2 text-ink">{r.what_label}</td>
                    <td className="px-3 py-2 text-ink">{timesText(r.times)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {total > LIMIT && (
            <div className="flex flex-wrap items-center justify-between gap-3 mt-3 text-sm">
              <p className="text-archive">{formatNumber(offset + 1)}–{formatNumber(Math.min(offset + LIMIT, total))} of {formatNumber(total)}</p>
              <div className="flex gap-2">
                <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))}
                  className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Newer</button>
                <button type="button" disabled={offset + LIMIT >= total} onClick={() => setOffset(offset + LIMIT)}
                  className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Older</button>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}

export default function LibraryPatronReadsPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const [params] = useSearchParams();
  const { hasPermission } = usePermissions();
  if (!orgId) return null;
  if (!hasPermission('library.manage')) {
    return (
      <div className="max-w-5xl mx-auto">
        <h1 className="text-2xl font-semibold text-ink">Who saw patrons&apos; details</h1>
        <p className="text-sm text-ink mt-2">Seeing this takes the permission to manage the library.</p>
      </div>
    );
  }
  return (
    <div className="max-w-5xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex items-center gap-4 min-w-0">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><Eye size={28} className="text-bark" /></div>
          <div>
            <h1 className="text-2xl font-semibold text-ink">Who saw patrons&apos; details</h1>
            <p className="text-sm text-archive mt-0.5">
              Each time staff are shown a patron&apos;s details, the log says who, whose, what and on what day.
              Lending, taking back and other work for a patron is in their loans and accounts, not here.
            </p>
          </div>
        </div>
      </div>
      <Log orgId={orgId} patronId={params.get('patron')} />
    </div>
  );
}
