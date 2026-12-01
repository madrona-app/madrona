/**
 * PatronLoans — the copies a patron has on loan, due soonest first, on their
 * page, with a way to lend them more. Shown to those who may see loans
 * (library.circulation.view).
 */
import { useId } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getLibraryLoans } from '../../lib/api/library';
import { formatDateShort, formatNumber } from '@/lib/formatters';
import { copyLabel } from './libraryRequests';

const SHOWN = 20;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

export default function PatronLoans({ orgId, patronId, canLend }: { orgId: string; patronId: string; canLend: boolean }) {
  const uid = useId();
  const { data, isLoading, error } = useQuery({
    queryKey: ['library-loans', orgId, 'patron', patronId],
    queryFn: () => getLibraryLoans(orgId, { status: 'open', patron_id: patronId, limit: SHOWN }),
  });
  const base = `/organizations/${orgId}/library`;
  const loans = data?.items ?? [];
  const overdue = loans.filter((l) => l.overdue).length;

  return (
    <section aria-labelledby={`${uid}-title`} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mt-6">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
        <h2 id={`${uid}-title`} className="text-lg font-medium text-ink">On loan</h2>
        {canLend && (
          <Link to={`${base}/loans?patron=${patronId}`} className={`btn btn-secondary min-h-[44px] flex items-center ${focusRing}`}>
            Check out to this patron
          </Link>
        )}
      </div>
      {isLoading ? (
        <p className="text-sm text-archive">Loading loans…</p>
      ) : error ? (
        <p role="alert" className="text-sm text-semantic-error">Could not load loans: {(error as Error).message}</p>
      ) : loans.length === 0 ? (
        <p className="text-sm text-archive">Nothing on loan.</p>
      ) : (
        <>
          {overdue > 0 && <p className="text-sm font-medium text-semantic-error mb-2">{formatNumber(overdue)} overdue</p>}
          <ul className="divide-y divide-lichen">
            {loans.map((l) => (
              <li key={l.loan_id} className="py-2 flex flex-wrap justify-between gap-2">
                {l.item ? (
                  <Link to={`${base}/${l.item.bib_record_id}`} className={`text-bark hover:text-copper-dark rounded ${focusRing}`}>{copyLabel(l.item)}</Link>
                ) : <span className="text-archive">{copyLabel(null)}</span>}
                <span className={`text-sm ${l.overdue ? 'text-semantic-error font-medium' : 'text-archive'}`}>
                  {l.overdue ? 'Overdue: was due' : 'Due'} {formatDateShort(l.due_at)}
                </span>
              </li>
            ))}
          </ul>
          {data && data.total > loans.length && (
            <p className="text-sm text-archive mt-2">
              The {formatNumber(loans.length)} due soonest of {formatNumber(data.total)}.{' '}
              <Link to={`${base}/loans?patron=${patronId}`} className={`text-bark underline rounded ${focusRing}`}>All their loans</Link>
            </p>
          )}
        </>
      )}
    </section>
  );
}
