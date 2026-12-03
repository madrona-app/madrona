/**
 * NoticeLetters — letters to print for notices that couldn't be emailed,
 * because the patron has no email address: one letter for each patron and
 * kind, saying what the email would have said, with the patron's address
 * placed for a window envelope. Printing downloads a PDF and marks the
 * letters printed; a letter printed lately can be printed again.
 * Printing takes library.circulation.manage.
 * Backend: routers/library_notices.py (/letters), services/library_notice_letters.py.
 */
import { useId, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Printer } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  getLibraryNoticeLetters,
  libraryNoticeLettersQueryKey,
  libraryNoticesQueryKey,
  printLibraryNoticeLetters,
  type LibraryNoticeLetter,
} from '../../lib/api/library';
import { formatDateShort, formatNumber } from '@/lib/formatters';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

function save(file: { blob: Blob; filename: string }) {
  const url = URL.createObjectURL(file.blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = file.filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Rows({ letters, printed, onAgain, busy }: {
  letters: LibraryNoticeLetter[]; printed?: boolean; onAgain?: (l: LibraryNoticeLetter) => void; busy: boolean;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-archive border-b border-lichen">
            <th scope="col" className="py-2 pr-4 font-medium">Patron</th>
            <th scope="col" className="py-2 pr-4 font-medium">Notice</th>
            <th scope="col" className="py-2 pr-4 font-medium">About</th>
            <th scope="col" className="py-2 pr-4 font-medium">{printed ? 'Printed' : 'Postal address'}</th>
            {onAgain && <th scope="col" className="py-2 pr-4 font-medium"><span className="sr-only">Print again</span></th>}
          </tr>
        </thead>
        <tbody>
          {letters.map((l) => (
            <tr key={l.batch_id} className="border-b border-lichen/60 align-top">
              <td className="py-2 pr-4">
                {l.patron ?? 'A patron no longer named'}
                {l.card_number && <span className="block text-xs text-archive">{l.card_number}</span>}
              </td>
              <td className="py-2 pr-4">{l.kind_label}</td>
              <td className="py-2 pr-4">{formatNumber(l.items)} {l.items === 1 ? 'item' : 'items'}</td>
              <td className="py-2 pr-4">
                {printed ? formatDateShort(l.printed_at ?? null)
                  : l.has_address ? 'Yes' : <span className="text-semantic-error">None: give it at the desk</span>}
              </td>
              {onAgain && (
                <td className="py-2 pr-4">
                  <button type="button" disabled={busy} onClick={() => onAgain(l)}
                    className={`text-sm text-copper-dark underline underline-offset-2 rounded disabled:opacity-60 ${focusRing}`}>
                    Print again<span className="sr-only">: {l.patron ?? 'patron'}, {l.kind_label}</span>
                  </button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function NoticeLetters({ orgId, canPrint }: { orgId: string; canPrint: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [page, setPage] = useState<'letter' | 'a4'>('letter');
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState('');
  const [error, setError] = useState('');
  const letters = useQuery({
    queryKey: libraryNoticeLettersQueryKey(orgId),
    queryFn: () => getLibraryNoticeLetters(orgId),
    enabled: !!orgId,
  });

  const print = async (batchIds?: string[]) => {
    setBusy(true);
    setError('');
    setSaid('Making the letters');
    try {
      const file = await printLibraryNoticeLetters(orgId, { page, ...(batchIds ? { batch_ids: batchIds } : {}) });
      save(file);
      setSaid(`Downloaded ${file.filename}. Print it, fold each letter for a window envelope, and post them.`);
      void queryClient.invalidateQueries({ queryKey: libraryNoticeLettersQueryKey(orgId) });
      void queryClient.invalidateQueries({ queryKey: libraryNoticesQueryKey(orgId) });
    } catch (err) {
      setSaid('');
      setError(`The letters could not be made: ${getFriendlyErrorMessage(err)}`);
    } finally {
      setBusy(false);
    }
  };

  if (letters.isLoading || letters.isError || !letters.data) return null;
  const { waiting, printed } = letters.data;
  if (!waiting.length && !printed.length) return null;

  return (
    <section aria-labelledby={`${id}-title`} className="mb-6 bg-parchment border border-lichen rounded-lg px-6 py-4 space-y-3">
      <h2 id={`${id}-title`} className="text-lg font-medium text-ink flex items-center gap-2">
        <Printer size={18} aria-hidden="true" className="text-bark" />
        Letters to print
      </h2>
      <p className="text-sm text-accessible-gray">
        Patrons with no email address get their notices by post: one letter for each patron and notice, saying what the
        email would have, with their address placed for a window envelope.
      </p>
      {waiting.length ? (
        <>
          <Rows letters={waiting} busy={busy} />
          {canPrint && (
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label htmlFor={`${id}-page`} className="block text-sm font-medium text-ink mb-1">Paper</label>
                <select id={`${id}-page`} value={page} onChange={(e) => setPage(e.target.value as 'letter' | 'a4')} className={fieldClass}>
                  <option value="letter">Letter</option>
                  <option value="a4">A4</option>
                </select>
              </div>
              <button type="button" onClick={() => void print()} disabled={busy}
                className={`btn btn-primary min-h-[44px] ${focusRing}`}>
                {busy ? 'Making them…' : `Print ${formatNumber(waiting.length)} ${waiting.length === 1 ? 'letter' : 'letters'} (PDF)`}
              </button>
            </div>
          )}
        </>
      ) : (
        <p className="text-sm text-ink">Every letter has been printed.</p>
      )}
      <div role="status" aria-live="polite" className="text-sm text-ink min-h-[1.25rem]">{said}</div>
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      {printed.length > 0 && (
        <details>
          <summary className={`cursor-pointer text-sm text-copper-dark rounded ${focusRing}`}>
            Printed lately ({formatNumber(printed.length)})
          </summary>
          <div className="mt-2">
            <Rows letters={printed} printed busy={busy} onAgain={canPrint ? (l) => void print([l.batch_id]) : undefined} />
          </div>
        </details>
      )}
    </section>
  );
}
