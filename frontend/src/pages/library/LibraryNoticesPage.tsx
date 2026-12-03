/**
 * LibraryNoticesPage — the notices sent to patrons.
 *
 * Route: /organizations/:orgId/library/notices
 *         (?patron=<id> lists that patron's notices)
 *
 * Every notice made: a copy ready to collect, a loan due soon, overdue, or
 * declared lost, with what it was about and whether its email went. Notices for patrons
 * with no email address are listed for the desk to tell them another way,
 * and printed as letters to post (NoticeLetters).
 * The schedule sends notices every 15 minutes within the library's sending
 * hours; "Send now" sends what is due at once. Which notices are sent, and
 * when, is set in the library's settings. Seeing notices takes
 * library.circulation.view; sending now, library.circulation.manage.
 * Backend: routers/library_notices.py.
 */
import { useId, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { Mail } from 'lucide-react';
import {
  getLibraryNotices,
  getLibraryPatron,
  libraryNoticesQueryKey,
  sendLibraryNotices,
  type LibraryNotice,
  type LibraryNoticeKind,
  type LibraryNoticeStatus,
} from '../../lib/api/library';
import { formatDateShort, formatDayShort, formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { noticeAbout, noticeName, sendSummary } from '../../components/library/noticeText';
import NoticeLetters from '../../components/library/NoticeLetters';

const LIMIT = 25;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const th = 'px-4 py-3 text-left text-sm font-medium text-ink';
const linkClass = `text-bark hover:text-copper-dark underline underline-offset-2 rounded ${focusRing}`;

const STATUSES: { value: LibraryNoticeStatus | 'all'; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'sent', label: 'Sent' },
  { value: 'failed', label: 'Not sent' },
  { value: 'no_address', label: 'No email address' },
  { value: 'queued', label: 'Waiting to be sent' },
];
const KINDS: { value: LibraryNoticeKind | 'all'; label: string }[] = [
  { value: 'all', label: 'All notices' },
  { value: 'hold_ready', label: 'Ready to collect' },
  { value: 'due_soon', label: 'Due soon' },
  { value: 'overdue', label: 'Overdue' },
  { value: 'lost', label: 'Lost' },
];

function StatusCell({ notice }: { notice: LibraryNotice }) {
  const tone = notice.status === 'sent' ? 'text-ink'
    : notice.status === 'queued' ? 'text-archive' : 'text-semantic-error';
  return (
    <>
      <span className={tone}>{notice.status_label}</span>
      {notice.sent_at && <span className="block text-sm text-archive">{formatDateShort(notice.sent_at)}</span>}
      {notice.status === 'no_address' && (notice.printed_at
        ? <span className="block text-sm text-archive">Letter printed {formatDateShort(notice.printed_at)}</span>
        : <span className="block text-sm text-archive">Tell them by telephone, or print a letter.</span>)}
      {notice.status === 'failed' && notice.last_error && (
        <span className="block text-sm text-archive">
          {notice.last_error}{notice.attempts > 0 ? ` Tried ${notice.attempts} time${notice.attempts === 1 ? '' : 's'}.` : ''}
        </span>
      )}
    </>
  );
}

export default function LibraryNoticesPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const [params] = useSearchParams();
  const patronId = params.get('patron');
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const canSend = hasPermission('library.circulation.manage');
  const canSeePatrons = hasPermission('library.patrons.view');
  const [status, setStatus] = useState<LibraryNoticeStatus | 'all'>('all');
  const [kind, setKind] = useState<LibraryNoticeKind | 'all'>('all');
  const [offset, setOffset] = useState(0);
  const [sending, setSending] = useState(false);
  const [said, setSaid] = useState('');
  const [failure, setFailure] = useState('');

  const { data: patron } = useQuery({
    queryKey: ['library-patron', orgId, patronId],
    queryFn: () => getLibraryPatron(orgId!, patronId!),
    enabled: !!orgId && !!patronId,
    retry: false,
  });
  const { data, isLoading, error } = useQuery({
    queryKey: [...libraryNoticesQueryKey(orgId), patronId, status, kind, offset],
    queryFn: () => getLibraryNotices(orgId!, {
      patron_id: patronId || undefined, status, kind, limit: LIMIT, offset,
    }),
    enabled: !!orgId,
    placeholderData: keepPreviousData,
  });

  if (!orgId) return null;
  const base = `/organizations/${orgId}/library`;
  const notices = data?.items ?? [];
  const total = data?.total ?? 0;

  const sendNow = async () => {
    if (sending) return;
    setSending(true);
    setFailure('');
    setSaid('');
    try {
      setSaid(sendSummary(await sendLibraryNotices(orgId)));
      void queryClient.invalidateQueries({ queryKey: libraryNoticesQueryKey(orgId) });
    } catch (err) {
      setFailure(`The notices could not be sent: ${(err as Error).message}`);
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="max-w-6xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-3">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><Mail size={28} className="text-bark" /></div>
            <div>
              <h1 className="text-2xl font-semibold text-ink">
                Notices to patrons{patronId && patron ? `: ${patron.display_name}` : ''}
              </h1>
              <p className="text-sm text-archive mt-0.5">{data ? `${formatNumber(total)} shown` : 'Loading…'}</p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            {patronId && <Link to="." className={`btn btn-tertiary min-h-[44px] flex items-center ${focusRing}`}>All notices</Link>}
            {canSend && (
              <button
                type="button"
                onClick={() => void sendNow()}
                aria-disabled={sending || undefined}
                className={`btn btn-primary min-h-[44px] ${focusRing}`}
              >
                {sending ? 'Sending…' : 'Send now'}
              </button>
            )}
          </div>
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Emails telling patrons a copy is ready to collect, a loan is due soon, a loan is overdue, or a loan was
          declared lost and what they were charged. Each is sent once,
          every 15 minutes between 7 in the morning and 9 at night, library time; a patron&apos;s notices of one kind go
          in one email. Send now sends what is due at once. Which notices are sent, and when, is set in the{' '}
          <Link to={`${base}/settings`} className={linkClass}>library settings</Link>.
        </p>
      </div>

      {data && !data.email_enabled && (
        <p className="bg-semantic-warning/10 border border-semantic-warning/30 rounded-lg p-4 mb-4 text-ink">
          Email is turned off on this server, so no notices are made or sent. Ask whoever runs Madrona to turn it on.
        </p>
      )}
      {data && data.email_enabled && !data.notices_on && (
        <p className="bg-semantic-warning/10 border border-semantic-warning/30 rounded-lg p-4 mb-4 text-ink">
          No notices are turned on. Choose which to send in the{' '}
          <Link to={`${base}/settings`} className={linkClass}>library settings</Link>.
        </p>
      )}
      <p role="status" aria-live="polite" className={said ? 'bg-semantic-success/10 border border-semantic-success/30 rounded-lg p-4 mb-4 text-ink' : 'sr-only'}>
        {said}
      </p>
      {failure && <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 mb-4 text-semantic-error">{failure}</p>}

      {!patronId && <NoticeLetters orgId={orgId} canPrint={canSend} />}

      <div className="flex flex-wrap items-end gap-4 mb-4">
        <div>
          <label htmlFor={`${uid}-status`} className="block text-sm font-medium text-ink mb-1">Show</label>
          <select
            id={`${uid}-status`}
            value={status}
            onChange={(e) => { setStatus(e.target.value as LibraryNoticeStatus | 'all'); setOffset(0); }}
            className={fieldClass}
          >
            {STATUSES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${uid}-kind`} className="block text-sm font-medium text-ink mb-1">Notice</label>
          <select
            id={`${uid}-kind`}
            value={kind}
            onChange={(e) => { setKind(e.target.value as LibraryNoticeKind | 'all'); setOffset(0); }}
            className={fieldClass}
          >
            {KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
          </select>
        </div>
      </div>

      {isLoading && !data ? (
        <div className="flex justify-center py-16"><MadronaLoader label="Loading notices…" /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load the notices: {(error as Error).message}
        </p>
      ) : notices.length === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
          <h2 className="text-lg font-medium text-forest">No notices</h2>
          <p className="text-sm text-archive mt-1">
            {status === 'all' && kind === 'all' ? 'None has been sent yet.' : 'None of these.'}
          </p>
        </div>
      ) : (
        <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
          <table className="w-full">
            <caption className="sr-only">
              Notices{total > LIMIT ? `, showing ${offset + 1} to ${Math.min(offset + LIMIT, total)} of ${total}` : ''}
            </caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className={th}>Notice</th>
                <th scope="col" className={th}>Patron</th>
                <th scope="col" className={th}>About</th>
                <th scope="col" className={th}>Made</th>
                <th scope="col" className={th}>Email</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {notices.map((n) => (
                <tr key={n.notice_id} className="align-top">
                  <th scope="row" className="px-4 py-3 text-left font-medium text-ink">{noticeName(n)}</th>
                  <td className="px-4 py-3 text-ink">
                    {!n.patron ? <span className="text-archive">{n.anonymized ? 'Patron not kept' : 'A deleted patron'}</span> : (
                      <>
                        {canSeePatrons ? (
                          <Link to={`${base}/patrons/${n.patron.patron_id}`} className={`text-bark hover:text-copper-dark rounded ${focusRing}`}>
                            {n.patron.display_name}
                          </Link>
                        ) : n.patron.display_name}
                        {n.patron.card_number && <span className="block text-sm text-archive">Card {n.patron.card_number}</span>}
                      </>
                    )}
                  </td>
                  <td className="px-4 py-3 text-ink">{noticeAbout(n)}</td>
                  <td className="px-4 py-3 text-ink">{formatDayShort(n.created_at.slice(0, 10))}</td>
                  <td className="px-4 py-3"><StatusCell notice={n} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {total > LIMIT && (
        <div className="flex items-center justify-between gap-4 mt-4">
          <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Previous</button>
          <span className="text-sm text-archive">{`${offset + 1}–${Math.min(offset + LIMIT, total)} of ${total}`}</span>
          <button type="button" disabled={offset + LIMIT >= total} onClick={() => setOffset(offset + LIMIT)} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Next</button>
        </div>
      )}
    </div>
  );
}
