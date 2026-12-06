/**
 * PatronSharing — on a patron's page: whether they agree to their data going
 * to each organization the library gives patron data to, recorded and
 * withdrawn here, the consents before, and what of their data went where.
 * Seeing it takes library.patrons.view; recording library.patrons.edit.
 * Backend: routers/library_sharing.py. The form opened for an organization
 * takes focus, and gives it back to that organization's button when it closes.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CONSENT_METHODS,
  getPatronSharing,
  givePatronConsent,
  withdrawPatronConsent,
  type ConsentMethod,
  type LibraryPatronSharing,
} from '../../lib/api/library';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { formatDateTime, formatDayShort, formatNumber } from '@/lib/formatters';
import { consentText, disclosureTo, withdrawnText } from './sharingText';
import { firstField, useFocusWhenLost } from '../../lib/focusWhenLost';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;

type Recipient = LibraryPatronSharing['recipients'][number];

function Record({ recipient, withdrawing, onDone, onCancel }: {
  recipient: Recipient;
  withdrawing: boolean;
  onDone: (how: ConsentMethod, note: string) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [how, setHow] = useState<ConsentMethod>('desk');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await onDone(how, note);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
      setBusy(false);
    }
  };
  const verb = withdrawing ? 'withdrew' : 'agreed';
  return (
    <form onSubmit={(e) => void submit(e)} aria-label={`${withdrawing ? 'Withdraw' : 'Record'}: ${recipient.name}`}
      className="mt-2 p-3 border border-lichen rounded-lg space-y-3">
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-how`} className="block text-sm font-medium text-ink mb-1">How they {verb}</label>
          <select id={`${id}-how`} value={how} onChange={(e) => setHow(e.target.value as ConsentMethod)} className={fieldClass}>
            {CONSENT_METHODS.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
          </select>
        </div>
        {!withdrawing && (
          <div>
            <label htmlFor={`${id}-note`} className="block text-sm font-medium text-ink mb-1">Note (optional)</label>
            <input id={`${id}-note`} value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000}
              aria-describedby={`${id}-note-hint`} className={fieldClass} />
            <p id={`${id}-note-hint`} className="text-xs text-archive mt-1">Where the signed form is kept, say.</p>
          </div>
        )}
      </div>
      {!withdrawing && (
        <p className="text-sm text-archive">They were told what it gets their data for: {recipient.purpose}</p>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="submit" aria-disabled={busy || undefined} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {busy ? 'Saving…' : withdrawing ? 'Withdraw consent' : 'Record consent'}
        </button>
        <button type="button" onClick={onCancel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
      </div>
    </form>
  );
}

export default function PatronSharing({ orgId, patronId, patronName, canEdit }: {
  orgId: string; patronId: string; patronName: string; canEdit: boolean;
}) {
  const queryClient = useQueryClient();
  const key = ['library-patron-sharing', orgId, patronId];
  const { data, isLoading, error } = useQuery({ queryKey: key, queryFn: () => getPatronSharing(orgId, patronId) });
  const [open, setOpen] = useState<{ recipientId: string; withdrawing: boolean } | null>(null);
  const [said, setSaid] = useState('');
  const sharing = `/organizations/${orgId}/library/sharing`;
  // The organization whose form was opened last: focus goes back to it.
  const [last, setLast] = useState<string | null>(null);
  const listRef = useRef<HTMLUListElement>(null);
  useFocusWhenLost(open ? `${open.recipientId}:${open.withdrawing}` : null, () => {
    const row = listRef.current?.querySelector<HTMLElement>(`[data-recipient="${open?.recipientId ?? last}"]`);
    return open ? firstField(row?.querySelector('form')) : row?.querySelector<HTMLElement>('button') ?? row;
  });

  if (isLoading) return <p className="text-sm text-archive">Loading…</p>;
  if (error || !data) {
    return <p role="alert" className="text-sm text-semantic-error">Could not load what is shared: {(error as Error)?.message}</p>;
  }

  const done = (next: LibraryPatronSharing, words: string) => {
    queryClient.setQueryData(key, next);
    void queryClient.invalidateQueries({ queryKey: ['library-recipients', orgId] });
    setOpen(null);
    setSaid(words);
  };
  const earlier = data.history.filter((c) => c.withdrawn_at);

  return (
    <div className="space-y-4">
      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {data.recipients.length === 0 ? (
        <p className="text-sm text-archive">
          The library gives patron data to no other organization.{' '}
          <Link to={sharing} className={linkClass}>Sharing patron data</Link>
        </p>
      ) : (
        <ul ref={listRef} className="divide-y divide-lichen">
          {data.recipients.map((r) => (
            <li key={r.recipient_id} data-recipient={r.recipient_id} tabIndex={-1} className="py-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-medium text-ink">
                    {r.name}
                    {!r.is_active && <span className="ml-2 text-sm font-normal text-archive">Nothing goes to it now</span>}
                  </p>
                  <p className="text-sm text-archive">{r.purpose}</p>
                  <p className={`text-sm ${r.consent ? 'text-ink' : 'text-archive'}`}>
                    {r.consent ? consentText(r.consent) : 'Not agreed: nothing of theirs goes to it.'}
                  </p>
                  {r.consent?.note && <p className="text-sm text-archive">{r.consent.note}</p>}
                </div>
                {canEdit && open?.recipientId !== r.recipient_id && (r.consent || r.is_active) && (
                  <button type="button"
                    onClick={() => { setLast(r.recipient_id); setOpen({ recipientId: r.recipient_id, withdrawing: !!r.consent }); }}
                    aria-label={`${r.consent ? 'Withdraw consent' : 'Record their agreement'}: ${r.name}`}
                    className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
                    {r.consent ? 'Withdraw' : 'Record their agreement'}
                  </button>
                )}
              </div>
              {open?.recipientId === r.recipient_id && (
                <Record
                  recipient={r}
                  withdrawing={open.withdrawing}
                  onCancel={() => setOpen(null)}
                  onDone={async (how, note) => {
                    if (open.withdrawing && r.consent) {
                      done(await withdrawPatronConsent(orgId, patronId, r.consent.consent_id, how),
                        `Withdrawn: nothing more of ${patronName}'s goes to ${r.name}.`);
                    } else {
                      done(await givePatronConsent(orgId, patronId, { recipient_id: r.recipient_id, how, note: note || null }),
                        `Recorded: ${patronName} agrees to ${r.name}.`);
                    }
                  }}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {earlier.length > 0 && (
        <details>
          <summary className={`cursor-pointer text-sm text-copper-dark rounded ${focusRing}`}>
            Consents withdrawn ({formatNumber(earlier.length)})
          </summary>
          <ul className="mt-2 space-y-1 text-sm text-ink">
            {earlier.map((c) => (
              <li key={c.consent_id}>{c.recipient}: {consentText(c)} {withdrawnText(c)}</li>
            ))}
          </ul>
        </details>
      )}
      <div>
        <h3 className="text-sm font-medium text-ink mb-1">What of their data went where</h3>
        {data.disclosures.length === 0 ? (
          <p className="text-sm text-archive">Nothing of theirs has gone to another organization.</p>
        ) : (
          <ul className="divide-y divide-lichen text-sm">
            {data.disclosures.map((d) => (
              <li key={d.disclosure_id} className="py-1.5 flex flex-wrap justify-between gap-2">
                <span className="text-ink">{d.what} <span className="text-archive">· {disclosureTo(d)}</span></span>
                <span className="text-archive">{d.on ? formatDayShort(d.on) : formatDateTime(d.at)}</span>
              </li>
            ))}
          </ul>
        )}
        <p className="text-xs text-archive mt-1">
          {data.disclosures_total > data.disclosures.length && (
            <>
              {formatNumber(data.disclosures.length)} of {formatNumber(data.disclosures_total)}:{' '}
              <Link to={`${sharing}?patron=${patronId}`} className={linkClass}>all of theirs</Link>.{' '}
            </>
          )}
          Files of patrons downloaded for the library&apos;s own use are in <Link to={sharing} className={linkClass}>the log</Link>,
          not listed here.
        </p>
      </div>
    </div>
  );
}
