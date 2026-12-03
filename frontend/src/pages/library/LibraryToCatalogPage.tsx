/**
 * LibraryToCatalogPage — brief records added at the loan desk, waiting to
 * be catalogued.
 *
 * Route: /organizations/:orgId/library/to-catalog
 *
 * Each was made so a copy with no record could be lent (FastAdd), and is
 * hidden from the public catalog. Oldest first; each opens its record, where
 * a cataloguer finishes it and marks it catalogued. Takes library.view.
 * Backend: routers/library_fast_add.py.
 */
import { useParams, Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ClipboardList } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { getLibraryToCatalog, libraryToCatalogQueryKey, recordTypeLabel } from '../../lib/api/library';
import { formatDateTime, formatNumber } from '@/lib/formatters';
import { MadronaLoader } from '../../components/ui/MadronaLoader';

const linkClass =
  'text-bark hover:text-copper-dark underline underline-offset-2 rounded focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

export default function LibraryToCatalogPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const waiting = useQuery({
    queryKey: libraryToCatalogQueryKey(orgId),
    queryFn: () => getLibraryToCatalog(orgId),
    enabled: !!orgId,
  });
  const items = waiting.data?.items ?? [];
  const total = waiting.data?.total ?? 0;

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-4 min-w-0">
      <div>
        <h1 className="text-xl font-semibold text-ink flex items-center gap-2">
          <ClipboardList size={22} aria-hidden="true" className="text-bark" />
          To catalog
        </h1>
        <p className="text-sm text-accessible-gray mt-1">
          Brief records added at the loan desk so a copy could be lent. Each is hidden from the public catalog until it
          is catalogued: open it, complete it, and mark it catalogued.
        </p>
      </div>
      {waiting.isLoading ? (
        <MadronaLoader />
      ) : waiting.isError ? (
        <p role="alert" className="text-sm text-semantic-error">
          The list could not be loaded: {getFriendlyErrorMessage(waiting.error)}
        </p>
      ) : items.length === 0 ? (
        <p className="text-sm text-ink">Nothing is waiting: every record added at the desk has been catalogued.</p>
      ) : (
        <>
          <p className="text-sm text-ink">
            {formatNumber(total)} {total === 1 ? 'record is' : 'records are'} waiting
            {total > items.length ? `; the oldest ${formatNumber(items.length)} are listed` : ''}.
          </p>
          <div className="overflow-x-auto bg-parchment rounded-lg border border-lichen">
            <table className="w-full text-sm">
              <caption className="sr-only">Brief records waiting to be catalogued, oldest first</caption>
              <thead>
                <tr className="text-left text-archive border-b border-lichen">
                  <th scope="col" className="py-2 px-4 font-medium">Title</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Kind</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Barcodes</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Added</th>
                </tr>
              </thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.bib_record_id} className="border-b border-lichen/60 align-top">
                    <td className="py-2 px-4">
                      <Link to={`/organizations/${orgId}/library/${r.bib_record_id}`} className={linkClass}>{r.title}</Link>
                      {r.statement_of_responsibility && <span className="block text-xs text-archive">{r.statement_of_responsibility}</span>}
                    </td>
                    <td className="py-2 pr-4">{recordTypeLabel(r.record_type)}</td>
                    <td className="py-2 pr-4 font-mono">{r.barcodes.join(', ')}</td>
                    <td className="py-2 pr-4 whitespace-nowrap">
                      {formatDateTime(r.created_at)}
                      {r.created_by && <span className="block text-xs text-archive">{r.created_by}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
