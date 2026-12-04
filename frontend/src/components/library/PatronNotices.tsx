/**
 * PatronNotices — the notices sent to a patron, on their page: the most
 * recent first, what each was about, and whether its email went. Shown to
 * those who may see circulation (library.circulation.view).
 */
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getLibraryNotices, libraryNoticesQueryKey } from '../../lib/api/library';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { noticeAbout, noticeName } from './noticeText';

const SHOWN = 10;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

export default function PatronNotices({ orgId, patronId, hasEmail }: { orgId: string; patronId: string; hasEmail: boolean }) {
  const { data, isLoading, error } = useQuery({
    queryKey: [...libraryNoticesQueryKey(orgId), 'patron', patronId],
    queryFn: () => getLibraryNotices(orgId, { patron_id: patronId, limit: SHOWN }),
  });
  const all = `/organizations/${orgId}/library/notices?patron=${patronId}`;
  const notices = data?.items ?? [];

  return (
    <div>
      {!hasEmail && (
        <p className="text-sm text-archive mb-3">
          No email address: their notices are listed for the desk, to tell them by telephone or post.
        </p>
      )}
      {isLoading ? (
        <p className="text-sm text-archive">Loading notices…</p>
      ) : error ? (
        <p role="alert" className="text-sm text-semantic-error">Could not load notices: {(error as Error).message}</p>
      ) : notices.length === 0 ? (
        <p className="text-sm text-archive">No notices.</p>
      ) : (
        <>
          <ul className="divide-y divide-lichen">
            {notices.map((n) => (
              <li key={n.notice_id} className="py-2 flex flex-wrap justify-between gap-2">
                <span className="text-ink">
                  <span className="font-medium">{noticeName(n)}</span>
                  <span className="block text-sm text-archive">{noticeAbout(n)}</span>
                </span>
                <span className={`text-sm ${n.status === 'sent' ? 'text-archive' : 'text-semantic-error'}`}>
                  {n.status_label} · {formatDayShort(n.created_at.slice(0, 10))}
                </span>
              </li>
            ))}
          </ul>
          {data && data.total > notices.length && (
            <p className="text-sm text-archive mt-2">
              {formatNumber(notices.length)} of {formatNumber(data.total)}.{' '}
              <Link to={all} className={`text-copper-dark underline rounded ${focusRing}`}>All their notices</Link>
            </p>
          )}
        </>
      )}
    </div>
  );
}
