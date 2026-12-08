/**
 * PatronLoans — the copies a patron has on loan, due soonest first, on their
 * page. Shown to those who may see loans (library.circulation.view).
 */
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getLibraryLoans } from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';
import { dueText } from '../../lib/libraryDates';
import { copyLabel } from './libraryRequests';

const SHOWN = 20;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

export default function PatronLoans({ orgId, patronId }: { orgId: string; patronId: string }) {
  const { data, isLoading, error } = useQuery({
    queryKey: ['library-loans', orgId, 'patron', patronId],
    queryFn: () => getLibraryLoans(orgId, { status: 'open', patron_id: patronId, limit: SHOWN }),
  });
  const base = `/organizations/${orgId}/library`;
  const loans = data?.items ?? [];
  const overdue = loans.filter((l) => l.overdue).length;

  return (
    <div>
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
                  <Link to={`${base}/${l.item.bib_record_id}`} className={`text-copper-dark hover:text-ink rounded ${focusRing}`}>{copyLabel(l.item)}</Link>
                ) : <span className="text-archive">{copyLabel(null)}</span>}
                <span className={`text-sm ${l.overdue ? 'text-semantic-error font-medium' : 'text-archive'}`}>
                  {l.overdue ? 'Overdue: was due' : 'Due'} {dueText(l.due_on, l.due_time)}
                </span>
              </li>
            ))}
          </ul>
          {data && data.total > loans.length && (
            <p className="text-sm text-archive mt-2">
              The {formatNumber(loans.length)} due soonest of {formatNumber(data.total)}.{' '}
              <Link to={`${base}/loans?patron=${patronId}`} className={`text-copper-dark underline rounded ${focusRing}`}>All their loans</Link>
            </p>
          )}
        </>
      )}
    </div>
  );
}
