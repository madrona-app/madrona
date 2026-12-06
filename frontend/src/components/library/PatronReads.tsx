/**
 * PatronReads — on a patron's page, for the library's administrators: which
 * staff were shown the patron's details, what of them and on what day, the
 * latest first. Seeing it is logged too. The whole log: LibraryPatronReadsPage.
 * Backend: routers/library_reads.py.
 */
import { useId } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getLibraryPatronReads } from '../../lib/api/library';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { keptText, timesText } from './readLogText';

const SHOWN = 20;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;

export default function PatronReads({ orgId, patronId }: { orgId: string; patronId: string }) {
  const id = useId();
  const { data, isLoading, error } = useQuery({
    queryKey: ['library-patron-reads', orgId, { patron_id: patronId, limit: SHOWN }],
    queryFn: () => getLibraryPatronReads(orgId, { patron_id: patronId, limit: SHOWN }),
  });
  if (isLoading) return <p className="text-sm text-archive">Loading…</p>;
  if (error) return <p role="alert" className="text-sm text-semantic-error">Could not load who saw them: {getFriendlyErrorMessage(error)}</p>;
  const rows = data?.items ?? [];
  const total = data?.total ?? 0;
  return (
    <div className="space-y-3">
      <p className="text-sm text-archive">
        Each day a member of staff was shown this patron&apos;s details, and what of them. {keptText(data?.kept_days)}
      </p>
      {rows.length === 0 ? (
        <p className="text-sm text-archive">No one yet.</p>
      ) : (
        <>
          {/* Focusable so keyboard users can scroll a wide table (axe scrollable-region-focusable). */}
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
          <div className="overflow-x-auto" role="region" aria-labelledby={`${id}-cap`} tabIndex={0}>
            <table className="w-full text-sm border border-lichen rounded-lg">
              <caption id={`${id}-cap`} className="sr-only">Who saw this patron&apos;s details, latest day first</caption>
              <thead className="bg-stone/50">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Day</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Staff member</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">What</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Times that day</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.read_id} className="border-t border-lichen align-top">
                    <td className="px-3 py-2 text-archive whitespace-nowrap">{formatDayShort(r.day)}</td>
                    <th scope="row" className="px-3 py-2 text-left font-normal text-ink">{r.by ?? 'A deleted user'}</th>
                    <td className="px-3 py-2 text-ink">{r.what_label}</td>
                    <td className="px-3 py-2 text-ink">{timesText(r.times)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {total > rows.length && (
            <p className="text-sm text-archive">
              The latest {formatNumber(rows.length)} of {formatNumber(total)}.{' '}
              <Link to={`/organizations/${orgId}/library/patron-reads?patron=${patronId}`} className={linkClass}>
                All of them
              </Link>
            </p>
          )}
        </>
      )}
    </div>
  );
}
