/**
 * LibrarySharingPage — patron data going to other organizations: the
 * organizations it may go to and what for, and the log of what went where.
 *
 * Route: /organizations/:orgId/library/sharing   (?patron=… : one patron's)
 *
 * Patron data goes to an organization only for the patrons who agreed,
 * recorded on each patron's page: through a SIP2 account it runs, or in a
 * file of the patrons who agreed, downloaded here. Each time is logged, and
 * so is each download of patron data for the library's own use. Seeing it
 * takes library.patrons.view; changing the list library.circulation.manage;
 * downloading for an organization library.patrons.edit.
 * Backend: routers/library_sharing.py, services/library_sharing.py.
 * A form opened in a button's place takes focus and gives it back, and a
 * removed organization leaves focus on Add an organization (lib/focusWhenLost.ts).
 */
import { useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, Share2 } from 'lucide-react';
import {
  addLibraryRecipient,
  exportLibraryPatrons,
  getLibraryDisclosures,
  getLibraryRecipients,
  libraryRecipientsQueryKey,
  removeLibraryRecipient,
  updateLibraryRecipient,
  type LibraryDisclosureFilters,
  type LibraryRecipient,
} from '../../lib/api/library';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { firstField, useFocusWhenLost } from '../../lib/focusWhenLost';
import { formatDateTime, formatDayShort, formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import ConfirmDialog from '../../components/ConfirmDialog';
import { disclosureAbout, disclosureTo } from '../../components/library/sharingText';

const LIMIT = 100;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;
const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

function Section({ title, intro, action, children }: { title: string; intro?: ReactNode; action?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
        <h2 id={id} className="text-lg font-medium text-ink">{title}</h2>
        {action}
      </div>
      {intro && <div className="text-sm text-archive mb-3 space-y-2">{intro}</div>}
      {children}
    </section>
  );
}

interface Draft { name: string; purpose: string; contact: string }

function RecipientForm({ label, initial, onSave, onCancel }: {
  label: string;
  initial: Draft;
  onSave: (d: Draft) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState(initial);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    if (!draft.name.trim() || !draft.purpose.trim()) {
      setError('Give its name and what it gets patron data for.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      await onSave(draft);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
      setSaving(false);
    }
  };
  return (
    <form onSubmit={(e) => void submit(e)} noValidate aria-label={label} className="border border-lichen rounded-lg p-4 mb-4 space-y-3">
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-name`} className="block text-sm font-medium text-ink mb-1">Organization</label>
          <input id={`${id}-name`} value={draft.name} maxLength={200} className={fieldClass}
            onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
        </div>
        <div>
          <label htmlFor={`${id}-contact`} className="block text-sm font-medium text-ink mb-1">Who answers for it there (optional)</label>
          <input id={`${id}-contact`} value={draft.contact} maxLength={500} className={fieldClass}
            onChange={(e) => setDraft({ ...draft, contact: e.target.value })} />
        </div>
      </div>
      <div>
        <label htmlFor={`${id}-purpose`} className="block text-sm font-medium text-ink mb-1">What it gets patron data for</label>
        <textarea id={`${id}-purpose`} rows={2} value={draft.purpose} maxLength={4000} aria-describedby={`${id}-purpose-hint`}
          className={fieldClass} onChange={(e) => setDraft({ ...draft, purpose: e.target.value })} />
        <p id={`${id}-purpose-hint`} className="text-xs text-archive mt-1">
          In the words patrons are told when asked to agree, like &ldquo;To check your card when you borrow through
          interlibrary loan&rdquo;.
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="submit" aria-disabled={saving || undefined} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Saving…' : 'Save'}
        </button>
        <button type="button" onClick={onCancel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
      </div>
    </form>
  );
}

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

function Recipients({ orgId, canManage, canDownload }: { orgId: string; canManage: boolean; canDownload: boolean }) {
  const queryClient = useQueryClient();
  const key = libraryRecipientsQueryKey(orgId);
  const { data, isLoading, error } = useQuery({ queryKey: key, queryFn: () => getLibraryRecipients(orgId) });
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [removing, setRemoving] = useState<LibraryRecipient | null>(null);
  const [said, setSaid] = useState('');
  const [failure, setFailure] = useState('');
  // The organization changed last: its Change button gets focus back.
  const [last, setLast] = useState<string | null>(null);
  const areaRef = useRef<HTMLDivElement>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const stage = adding ? 'add' : editing ? `edit:${editing}` : 'list';
  useFocusWhenLost(stage, () => {
    const area = areaRef.current;
    if (adding) return firstField(area?.querySelector<HTMLElement>('[data-form="add"]'));
    if (editing) return firstField(area?.querySelector<HTMLElement>(`[data-recipient="${editing}"]`));
    return area?.querySelector<HTMLElement>(`[data-recipient="${last}"] [data-change]`) ?? addRef.current;
  });
  // One removed here: its row and buttons are gone.
  const removed = useRef(false);
  useFocusWhenLost(data, () => (removed.current ? addRef.current : null));
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: key });
    void queryClient.invalidateQueries({ queryKey: ['library-disclosures', orgId] });
  };

  const act = async (work: () => Promise<unknown>, words: string) => {
    setFailure('');
    try {
      await work();
      setSaid(words);
      refresh();
    } catch (err) {
      setFailure(getFriendlyErrorMessage(err));
    }
  };

  const recipients = data?.items ?? [];
  return (
    <Section
      title="Organizations"
      intro={(
        <>
          <p>
            The other organizations patron data may go to, and what for. Something goes to one only for the patrons
            who agreed, recorded on each patron&apos;s page: a SIP2 account it runs (on the{' '}
            <Link to={`/organizations/${orgId}/library/self-check`} className={linkClass}>self-check</Link> page) is
            told nothing of anyone else, not even that their card is valid, and a file for it holds only them.
          </p>
        </>
      )}
      action={canManage && !adding && (
        <button ref={addRef} type="button" onClick={() => { setAdding(true); setEditing(null); }} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          Add an organization
        </button>
      )}
    >
      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && <p role="alert" className="mb-3 text-sm text-semantic-error">{failure}</p>}
      <div ref={areaRef}>
      {adding && (
        <div data-form="add">
        <RecipientForm label="Add an organization" initial={{ name: '', purpose: '', contact: '' }}
          onCancel={() => setAdding(false)}
          onSave={async (d) => {
            const made = await addLibraryRecipient(orgId, { name: d.name.trim(), purpose: d.purpose.trim(), contact: d.contact.trim() || null });
            setAdding(false);
            setSaid(`Added ${made.name}.`);
            refresh();
          }} />
        </div>
      )}
      {isLoading ? (
        <p className="text-sm text-archive">Loading…</p>
      ) : error ? (
        <p role="alert" className="text-sm text-semantic-error">Could not load the organizations: {(error as Error).message}</p>
      ) : recipients.length === 0 && !adding ? (
        <p className="text-sm text-archive">None: patron data goes to no other organization.</p>
      ) : (
        <ul className="divide-y divide-lichen">
          {recipients.map((r) => editing === r.recipient_id ? (
            <li key={r.recipient_id} data-recipient={r.recipient_id} className="py-3">
              <RecipientForm label={`Change ${r.name}`} initial={{ name: r.name, purpose: r.purpose, contact: r.contact ?? '' }}
                onCancel={() => setEditing(null)}
                onSave={async (d) => {
                  await updateLibraryRecipient(orgId, r.recipient_id, { name: d.name.trim(), purpose: d.purpose.trim(), contact: d.contact.trim() || null });
                  setEditing(null);
                  setSaid(`Saved ${d.name.trim()}.`);
                  refresh();
                }} />
            </li>
          ) : (
            <li key={r.recipient_id} data-recipient={r.recipient_id} className="py-3 flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="font-medium text-ink">
                  {r.name}
                  {!r.is_active && <span className="ml-2 text-sm font-normal text-semantic-error">Out of use: nothing goes to it</span>}
                </p>
                <p className="text-sm text-ink">{r.purpose}</p>
                {r.contact && <p className="text-sm text-archive">{r.contact}</p>}
                <p className="text-sm text-archive">
                  {plural(r.consenting, 'patron agrees', 'patrons agree')}
                  {r.accounts.length > 0 && ` · Runs ${r.accounts.join(', ')}`}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {canDownload && r.is_active && (
                  <button type="button" className={`btn btn-tertiary flex items-center gap-2 min-h-[44px] ${focusRing}`}
                    aria-label={`Download the patrons who agree to ${r.name} (CSV)`}
                    onClick={() => void act(async () => {
                      const file = await exportLibraryPatrons(orgId, { for_recipient: r.recipient_id });
                      download(file.blob, file.filename);
                    }, `Downloaded the patrons who agree to ${r.name}. The download is in the log.`)}>
                    <Download size={18} aria-hidden="true" />
                    Who agrees (CSV)
                  </button>
                )}
                {canManage && (
                  <>
                    <button type="button" data-change onClick={() => { setLast(r.recipient_id); setEditing(r.recipient_id); setAdding(false); }}
                      aria-label={`Change ${r.name}`} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Change</button>
                    <button type="button" className={`btn btn-secondary min-h-[44px] ${focusRing}`}
                      aria-label={`${r.is_active ? 'Take out of use' : 'Put back in use'}: ${r.name}`}
                      onClick={() => void act(() => updateLibraryRecipient(orgId, r.recipient_id, { is_active: !r.is_active }),
                        r.is_active ? `Nothing more goes to ${r.name}.` : `${r.name} is back in use.`)}>
                      {r.is_active ? 'Take out of use' : 'Put back in use'}
                    </button>
                    {!r.in_use && (
                      <button type="button" onClick={() => setRemoving(r)} aria-label={`Remove ${r.name}`}
                        className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Remove</button>
                    )}
                  </>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      </div>
      <ConfirmDialog
        isOpen={removing !== null}
        onClose={() => setRemoving(null)}
        onConfirm={() => {
          const r = removing;
          setRemoving(null);
          if (!r) return;
          removed.current = true;
          void act(() => removeLibraryRecipient(orgId, r.recipient_id), `Removed ${r.name}.`);
        }}
        title={removing ? `Remove ${removing.name}?` : 'Remove this organization?'}
        message="No patron has agreed to it and nothing has gone to it, so nothing is lost."
        confirmText="Remove"
        confirmStyle="danger"
      />
    </Section>
  );
}

function Log({ orgId, patronId }: { orgId: string; patronId: string | null }) {
  const id = useId();
  const [to, setTo] = useState('');
  const [channel, setChannel] = useState<'' | 'sip2' | 'export'>('');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [offset, setOffset] = useState(0);
  const { data: recipients } = useQuery({
    queryKey: libraryRecipientsQueryKey(orgId), queryFn: () => getLibraryRecipients(orgId),
  });
  const filters: LibraryDisclosureFilters = {
    patron_id: patronId ?? undefined,
    recipient_id: to && to !== 'own' ? to : undefined,
    own_use: to === 'own' ? true : undefined,
    channel: channel || undefined,
    start: start || undefined,
    end: end || undefined,
    limit: LIMIT,
    offset,
  };
  const { data, isLoading, error } = useQuery({
    queryKey: ['library-disclosures', orgId, filters],
    queryFn: () => getLibraryDisclosures(orgId, filters),
    placeholderData: keepPreviousData,
  });
  const rows = data?.items ?? [];
  const total = data?.total ?? 0;
  const reset = () => setOffset(0);

  return (
    <Section
      title="What went where"
      intro={<p>Each time a SIP2 account another organization runs was told about a patron or acted for them, and each download of patron data: a file of patrons, or a report naming them. Newest first.</p>}
    >
      {patronId && (
        <p className="text-sm text-ink mb-3">
          One patron&apos;s only.{' '}
          <Link to={`/organizations/${orgId}/library/sharing`} className={linkClass}>Everyone&apos;s</Link>
        </p>
      )}
      <div role="search" aria-label="What went where" className="grid gap-3 sm:grid-cols-4 mb-4">
        <div>
          <label htmlFor={`${id}-to`} className="block text-sm font-medium text-ink mb-1">To</label>
          <select id={`${id}-to`} value={to} onChange={(e) => { setTo(e.target.value); reset(); }} className={fieldClass}>
            <option value="">Anyone</option>
            <option value="own">The library&apos;s own use</option>
            {(recipients?.items ?? []).map((r) => <option key={r.recipient_id} value={r.recipient_id}>{r.name}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${id}-channel`} className="block text-sm font-medium text-ink mb-1">How</label>
          <select id={`${id}-channel`} value={channel} onChange={(e) => { setChannel(e.target.value as typeof channel); reset(); }} className={fieldClass}>
            <option value="">Any way</option>
            <option value="sip2">Told over SIP2</option>
            <option value="export">Downloaded</option>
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
        <p className="text-sm text-archive">Nothing has gone anywhere{to || channel || start || end ? ' that matches' : ''}.</p>
      ) : (
        <>
          {/* Focusable so keyboard users can scroll a wide table (axe scrollable-region-focusable). */}
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
          <div className="overflow-x-auto" role="region" aria-labelledby={`${id}-cap`} tabIndex={0}>
            <table className="w-full text-sm border border-lichen rounded-lg">
              <caption id={`${id}-cap`} className="sr-only">What went where, newest first</caption>
              <thead className="bg-stone/50">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">When</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">What</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">To</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium text-ink">About</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((d) => (
                  <tr key={d.disclosure_id} className="border-t border-lichen align-top">
                    <td className="px-3 py-2 text-archive whitespace-nowrap">{d.on ? formatDayShort(d.on) : formatDateTime(d.at)}</td>
                    <th scope="row" className="px-3 py-2 text-left font-normal text-ink">{d.what}</th>
                    <td className="px-3 py-2 text-ink">{disclosureTo(d)}</td>
                    <td className="px-3 py-2 text-ink">
                      {d.patron_id && d.patron
                        ? <Link to={`/organizations/${orgId}/library/patrons/${d.patron_id}`} className={linkClass}>{disclosureAbout(d)}</Link>
                        : disclosureAbout(d)}
                    </td>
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
    </Section>
  );
}

export default function LibrarySharingPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const [params] = useSearchParams();
  const { hasPermission } = usePermissions();
  if (!orgId) return null;
  if (!hasPermission('library.patrons.view')) {
    return (
      <div className="max-w-5xl mx-auto">
        <h1 className="text-2xl font-semibold text-ink">Sharing patron data</h1>
        <p className="text-sm text-ink mt-2">Seeing this takes the permission to see patrons.</p>
      </div>
    );
  }
  return (
    <div className="max-w-5xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex items-center gap-4 min-w-0">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><Share2 size={28} className="text-bark" /></div>
          <div>
            <h1 className="text-2xl font-semibold text-ink">Sharing patron data</h1>
            <p className="text-sm text-archive mt-0.5">
              Patron data goes to another organization only with the patron&apos;s consent, and every time is logged.
            </p>
          </div>
        </div>
      </div>
      <Recipients orgId={orgId} canManage={hasPermission('library.circulation.manage')}
        canDownload={hasPermission('library.patrons.edit')} />
      <Log orgId={orgId} patronId={params.get('patron')} />
    </div>
  );
}
