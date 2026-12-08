/**
 * LibrarySelfCheckPage — the self-check machines, payment kiosks and proxy
 * servers that connect to the library over SIP2, and what each may do.
 *
 * Route: /organizations/:orgId/library/self-check   (library.circulation.manage)
 *
 * Where machines connect (the SIP2 server's port, and whether it uses TLS);
 * each machine's account: its login, what it may do (lend and renew, take
 * returns, take payments), whether it needs the patron's PIN and may be told
 * their contact details, the networks it may sign in from, the character set
 * it speaks, and when it last signed in. Adding one, or giving it a new
 * password, shows the password once, to type into the machine. One another
 * organization runs names it, and is then told about a patron only with
 * their consent, each time logged (LibrarySharingPage).
 * Backend: routers/library_self_check.py, app/sip2/.
 * The password shown takes focus; a form opened in a button's place takes it
 * and gives it back (lib/focusWhenLost.ts).
 */
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { firstField, useFocusWhenLost } from '../../lib/focusWhenLost';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ScanBarcode } from 'lucide-react';
import {
  addLibrarySelfCheckAccount,
  getLibraryRecipients,
  getLibrarySelfCheckAccounts,
  libraryRecipientsQueryKey,
  librarySelfCheckQueryKey,
  newLibrarySelfCheckPassword,
  removeLibrarySelfCheckAccount,
  SELF_CHECK_ENCODINGS,
  updateLibrarySelfCheckAccount,
  type LibraryRecipient,
  type LibrarySelfCheckAccount,
  type LibrarySelfCheckInput,
  type LibrarySelfCheckServer,
  type SelfCheckEncoding,
} from '../../lib/api/library';
import { formatDateShort, formatTime } from '@/lib/formatters';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import ConfirmDialog from '../../components/ConfirmDialog';
import { doingsText } from '../../components/library/selfCheckText';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

type Flag = 'may_lend' | 'may_take_returns' | 'may_take_payments' | 'requires_pin' | 'shares_contact';

const DOINGS: { key: Flag; label: string; hint: string }[] = [
  { key: 'may_lend', label: 'Lend and renew', hint: 'Check items out and renew them, by the circulation rules. It may also keep a card, which blocks the patron until staff see them.' },
  { key: 'may_take_returns', label: 'Take returns', hint: 'Check items in. A late item is fined; one someone is waiting for is set aside for the desk.' },
  { key: 'may_take_payments', label: 'Take payments', hint: 'Payments towards what patrons owe, oldest first, recorded as paid at this machine.' },
];
const PATRONS: { key: Flag; label: string; hint: string }[] = [
  { key: 'requires_pin', label: 'Needs the patron’s PIN', hint: 'To lend, renew or take payments, and to tell the machine anything about the patron. Proxy servers such as EZproxy use it to check a PIN.' },
  { key: 'shares_contact', label: 'May be told the patron’s address, email and telephone', hint: 'Off unless the machine needs them.' },
];

function Section({ title, intro, action, children }: { title: string; intro?: ReactNode; action?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
        <h2 id={id} className="text-lg font-medium text-ink">{title}</h2>
        {action}
      </div>
      {intro && <div className="text-sm text-archive mb-4 space-y-2">{intro}</div>}
      {children}
    </section>
  );
}

function ServerNote({ server }: { server: LibrarySelfCheckServer }) {
  return (
    <>
      <p className="text-ink">
        Machines connect to {server.address
          ? <strong className="font-mono">{server.address}</strong>
          : <>this server&apos;s address, port <strong className="font-mono">{server.port}</strong></>}
        {server.tls ? ', with TLS.' : '.'} They speak SIP2, version 2.00.
      </p>
      {!server.tls && (
        <p className="mt-2 p-3 rounded-lg bg-semantic-warning/10 border border-semantic-warning/30 text-sm text-ink">
          Without TLS, SIP2 sends machines&apos; passwords and patrons&apos; PINs as they are. Keep the port on a private
          network, or ask whoever runs Madrona to give the SIP2 server a certificate.
        </p>
      )}
      <p className="text-sm text-archive mt-2">
        The SIP2 server runs apart from the rest of Madrona; whoever runs Madrona starts it (the sip2 service).
      </p>
    </>
  );
}

/** A password shown once, with its login. */
function Shown({ login, password, onDone }: { login: string; password: string; onDone: () => void }) {
  const id = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  // Shown only once, at the top of the page: focus goes to it, whatever had it.
  useEffect(() => { headingRef.current?.focus(); }, [password]);
  return (
    <section aria-labelledby={id} className="mb-6 p-4 rounded-lg border border-bark/40 bg-bark/5">
      <h2 id={id} ref={headingRef} tabIndex={-1} className="text-lg font-medium text-ink mb-1">Type these into the machine now</h2>
      <p className="text-sm text-archive mb-3">The password is shown only this once. If it is lost, give the machine a new one.</p>
      <dl className="grid gap-2 sm:grid-cols-[8rem_1fr] mb-3">
        <dt className="text-sm font-medium text-ink">Login</dt>
        <dd className="font-mono text-ink break-all">{login}</dd>
        <dt className="text-sm font-medium text-ink">Password</dt>
        <dd className="font-mono text-ink break-all">{password}</dd>
      </dl>
      <button type="button" onClick={onDone} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
        I&apos;ve copied them
      </button>
    </section>
  );
}

interface Draft {
  name: string;
  institution_id: string;
  may_lend: boolean;
  may_take_returns: boolean;
  may_take_payments: boolean;
  requires_pin: boolean;
  shares_contact: boolean;
  encoding: SelfCheckEncoding;
  networks: string;
  is_active: boolean;
  /** '' : the library's own machine. */
  recipient_id: string;
}

const NEW_DRAFT: Draft = {
  name: '', institution_id: '', may_lend: true, may_take_returns: true, may_take_payments: false,
  requires_pin: true, shares_contact: false, encoding: 'utf-8', networks: '', is_active: true, recipient_id: '',
};

function draftOf(a: LibrarySelfCheckAccount): Draft {
  return {
    name: a.name, institution_id: a.institution_id ?? '', may_lend: a.may_lend, may_take_returns: a.may_take_returns,
    may_take_payments: a.may_take_payments, requires_pin: a.requires_pin, shares_contact: a.shares_contact,
    encoding: a.encoding, networks: a.allowed_networks.join('\n'), is_active: a.is_active,
    recipient_id: a.recipient_id ?? '',
  };
}

function inputOf(d: Draft): LibrarySelfCheckInput & { name: string } {
  return {
    name: d.name.trim(),
    institution_id: d.institution_id.trim() || null,
    may_lend: d.may_lend,
    may_take_returns: d.may_take_returns,
    may_take_payments: d.may_take_payments,
    requires_pin: d.requires_pin,
    shares_contact: d.shares_contact,
    encoding: d.encoding,
    allowed_networks: d.networks.split(/[\s,]+/).map((n) => n.trim()).filter(Boolean),
    is_active: d.is_active,
    recipient_id: d.recipient_id || null,
  };
}

function AccountForm({ label, initial, editing, recipients, orgId, onSave, onCancel }: {
  label: string;
  initial: Draft;
  editing: boolean;
  recipients: LibraryRecipient[];
  orgId: string;
  onSave: (input: LibrarySelfCheckInput & { name: string }) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState(initial);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft((d) => ({ ...d, [key]: value }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    if (!draft.name.trim()) {
      setError('Give the machine a name, like “Self-check by the door”.');
      return;
    }
    if (draft.institution_id.includes('|')) {
      setError('The name given to machines can’t contain |.');
      return;
    }
    setError('');
    setSaving(true);
    try {
      await onSave(inputOf(draft));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const checkbox = (f: { key: Flag; label: string; hint: string }) => (
    <div key={f.key} className="flex items-start gap-2">
      <input id={`${id}-${f.key}`} type="checkbox" checked={draft[f.key]} onChange={(e) => set(f.key, e.target.checked)}
        aria-describedby={`${id}-${f.key}-hint`} className="mt-1" />
      <div>
        <label htmlFor={`${id}-${f.key}`} className="text-sm text-ink">{f.label}</label>
        <p id={`${id}-${f.key}-hint`} className="text-xs text-archive">{f.hint}</p>
      </div>
    </div>
  );

  return (
    <form onSubmit={(e) => void submit(e)} noValidate aria-label={label} className="border border-lichen rounded-lg p-4 mb-4 space-y-4">
      {error && <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{error}</p>}
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-name`} className="block text-sm font-medium text-ink mb-1">Name</label>
          <input id={`${id}-name`} value={draft.name} onChange={(e) => set('name', e.target.value)} maxLength={200}
            className={fieldClass} />
        </div>
        <div>
          <label htmlFor={`${id}-encoding`} className="block text-sm font-medium text-ink mb-1">Character set</label>
          <select id={`${id}-encoding`} value={draft.encoding} onChange={(e) => set('encoding', e.target.value as SelfCheckEncoding)}
            aria-describedby={`${id}-encoding-hint`} className={fieldClass}>
            {SELF_CHECK_ENCODINGS.map((e) => <option key={e.value} value={e.value}>{e.label}</option>)}
          </select>
          <p id={`${id}-encoding-hint`} className="text-xs text-archive mt-1">As the machine&apos;s maker says; it matters for accented letters in titles and names.</p>
        </div>
      </div>
      <fieldset className="space-y-3">
        <legend className="text-sm font-medium text-ink mb-1">What it may do</legend>
        {DOINGS.map(checkbox)}
      </fieldset>
      <fieldset className="space-y-3">
        <legend className="text-sm font-medium text-ink mb-1">Patrons</legend>
        {PATRONS.map(checkbox)}
      </fieldset>
      <div>
        <label htmlFor={`${id}-recipient`} className="block text-sm font-medium text-ink mb-1">Run by</label>
        <select id={`${id}-recipient`} value={draft.recipient_id} onChange={(e) => set('recipient_id', e.target.value)}
          aria-describedby={`${id}-recipient-hint`} className={fieldClass}>
          <option value="">This library</option>
          {recipients.filter((r) => r.is_active || r.recipient_id === initial.recipient_id).map((r) => (
            <option key={r.recipient_id} value={r.recipient_id}>{r.is_active ? r.name : `${r.name} (out of use)`}</option>
          ))}
        </select>
        <p id={`${id}-recipient-hint`} className="text-xs text-archive mt-1">
          Another organization&apos;s system, such as an interlibrary loan system checking patrons, is told about a
          patron only if they agreed to their data going to that organization, and each time is logged. The
          organizations are listed under{' '}
          <Link to={`/organizations/${orgId}/library/sharing`} className={`text-copper-dark underline rounded ${focusRing}`}>Sharing patron data</Link>.
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-networks`} className="block text-sm font-medium text-ink mb-1">Signs in only from (optional)</label>
          <textarea id={`${id}-networks`} rows={3} value={draft.networks} onChange={(e) => set('networks', e.target.value)}
            aria-describedby={`${id}-networks-hint`} className={`${fieldClass} font-mono`} />
          <p id={`${id}-networks-hint`} className="text-xs text-archive mt-1">
            Addresses or networks, one a line, like 192.0.2.10 or 192.0.2.0/24. Empty: from anywhere.
          </p>
        </div>
        <div>
          <label htmlFor={`${id}-institution`} className="block text-sm font-medium text-ink mb-1">Name the library is given (optional)</label>
          <input id={`${id}-institution`} value={draft.institution_id} onChange={(e) => set('institution_id', e.target.value)}
            maxLength={64} aria-describedby={`${id}-institution-hint`} className={fieldClass} />
          <p id={`${id}-institution-hint`} className="text-xs text-archive mt-1">
            The institution ID, if the machine expects one. Empty: the library&apos;s MARC organization code, if it has one.
          </p>
        </div>
      </div>
      {editing && (
        <div className="flex items-start gap-2">
          <input id={`${id}-active`} type="checkbox" checked={draft.is_active} onChange={(e) => set('is_active', e.target.checked)}
            aria-describedby={`${id}-active-hint`} className="mt-1" />
          <div>
            <label htmlFor={`${id}-active`} className="text-sm text-ink">In use</label>
            <p id={`${id}-active-hint`} className="text-xs text-archive">Out of use, it can&apos;t sign in, and one signed in is disconnected.</p>
          </div>
        </div>
      )}
      <div className="flex flex-wrap gap-3">
        <button type="submit" aria-disabled={saving || undefined} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Saving…' : editing ? 'Save changes' : 'Add machine'}
        </button>
        <button type="button" onClick={onCancel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
      </div>
    </form>
  );
}

function AccountCard({ account, onEdit, onPassword, onRemove }: {
  account: LibrarySelfCheckAccount;
  onEdit: () => void;
  onPassword: () => void;
  onRemove: () => void;
}) {
  const id = useId();
  return (
    <li data-account={account.self_check_account_id} className="py-4 flex flex-wrap items-start justify-between gap-4" aria-labelledby={id}>
      <div className="min-w-0">
        <p id={id} className="font-medium text-ink">
          {account.name}
          {!account.is_active && <span className="ml-2 text-sm font-normal text-semantic-error">Not in use</span>}
        </p>
        <p className="text-sm text-ink">{doingsText(account)}</p>
        <p className="text-sm text-archive">
          Login <span className="font-mono text-ink">{account.login}</span>
          {' · '}{account.requires_pin ? 'Needs the PIN' : 'No PIN needed'}
          {account.shares_contact ? ' · Told contact details' : ''}
          {account.recipient_name ? ` · Run by ${account.recipient_name}: told only of patrons who agreed` : ''}
          {' · '}Library named “{account.institution_sent}”
        </p>
        <p className="text-sm text-archive">
          {account.allowed_networks.length > 0 ? `Signs in from ${account.allowed_networks.join(', ')}` : 'Signs in from anywhere'}
        </p>
        <p className="text-sm text-archive">
          {account.last_signed_in_at
            ? `Last signed in ${formatDateShort(account.last_signed_in_at)} ${formatTime(account.last_signed_in_at)}${account.last_signed_in_from ? ` from ${account.last_signed_in_from}` : ''}`
            : 'Never signed in'}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="button" data-change onClick={onEdit} aria-label={`Change ${account.name}`} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Change</button>
        <button type="button" onClick={onPassword} aria-label={`New password for ${account.name}`} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>New password</button>
        <button type="button" onClick={onRemove} aria-label={`Remove ${account.name}`} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Remove</button>
      </div>
    </li>
  );
}

export default function LibrarySelfCheckPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const queryClient = useQueryClient();
  const key = librarySelfCheckQueryKey(orgId);
  const { data, isLoading, error } = useQuery({ queryKey: key, queryFn: () => getLibrarySelfCheckAccounts(orgId), enabled: !!orgId });
  const { data: recipientList } = useQuery({
    queryKey: libraryRecipientsQueryKey(orgId), queryFn: () => getLibraryRecipients(orgId), enabled: !!orgId,
  });
  const recipients = recipientList?.items ?? [];
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [shown, setShown] = useState<{ login: string; password: string } | null>(null);
  const [renewing, setRenewing] = useState<LibrarySelfCheckAccount | null>(null);
  const [removing, setRemoving] = useState<LibrarySelfCheckAccount | null>(null);
  const [said, setSaid] = useState('');
  const [failure, setFailure] = useState('');
  // The machine changed last: its Change button gets focus back.
  const [last, setLast] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const stage = adding ? 'add' : editing ? `edit:${editing}` : shown ? 'shown' : 'list';
  useFocusWhenLost(stage, () => {
    const area = listRef.current;
    if (adding) return firstField(area?.querySelector<HTMLElement>('[data-form="add"]'));
    if (editing) return firstField(area?.querySelector<HTMLElement>(`[data-account="${editing}"]`));
    return area?.querySelector<HTMLElement>(`[data-account="${last}"] [data-change]`) ?? addRef.current;
  });
  // One removed here: its card and buttons are gone.
  const removed = useRef(false);
  useFocusWhenLost(data, () => (removed.current ? addRef.current : null));

  const refresh = () => queryClient.invalidateQueries({ queryKey: key });

  const add = async (input: LibrarySelfCheckInput & { name: string }) => {
    const made = await addLibrarySelfCheckAccount(orgId, input);
    setAdding(false);
    setShown({ login: made.login, password: made.password });
    setSaid(`Added ${made.name}.`);
    void refresh();
  };

  const save = async (account: LibrarySelfCheckAccount, input: LibrarySelfCheckInput) => {
    await updateLibrarySelfCheckAccount(orgId, account.self_check_account_id, input);
    setEditing(null);
    setSaid(`Saved ${input.name ?? account.name}.`);
    void refresh();
  };

  const newPassword = async () => {
    const account = renewing;
    setRenewing(null);
    if (!account) return;
    setFailure('');
    try {
      const fresh = await newLibrarySelfCheckPassword(orgId, account.self_check_account_id);
      setShown(fresh);
      setSaid(`${account.name} has a new password.`);
    } catch (err) {
      setFailure((err as Error).message);
    }
  };

  const remove = async () => {
    const account = removing;
    setRemoving(null);
    if (!account) return;
    removed.current = true;
    setFailure('');
    try {
      await removeLibrarySelfCheckAccount(orgId, account.self_check_account_id);
      setSaid(`Removed ${account.name}.`);
      void refresh();
    } catch (err) {
      setFailure((err as Error).message);
    }
  };

  const accounts = data?.items ?? [];
  return (
    <div className="max-w-5xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex items-center gap-4 min-w-0">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><ScanBarcode size={28} className="text-bark" /></div>
          <div>
            <h1 className="text-2xl font-semibold text-ink">Self-check machines</h1>
            <p className="text-sm text-archive mt-0.5">
              Self-check machines, payment kiosks and proxy servers that connect to the library over SIP2.
            </p>
          </div>
        </div>
      </div>
      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && <p role="alert" className="mb-4 text-sm text-semantic-error">{failure}</p>}
      {shown && <Shown login={shown.login} password={shown.password} onDone={() => setShown(null)} />}
      {isLoading ? (
        <div className="flex justify-center py-16"><MadronaLoader label="Loading self-check machines…" /></div>
      ) : error || !data ? (
        <p role="alert" className="text-semantic-error">The self-check machines could not be loaded: {(error as Error)?.message ?? 'try again'}.</p>
      ) : (
        <>
          <Section title="Connecting">
            <ServerNote server={data.server} />
          </Section>
          <Section
            title="Machines"
            intro={<p>Each machine signs in with its own login and password, and does only what it may. Everything it does follows the library&apos;s circulation rules, and patrons are told why in their own words.</p>}
            action={!adding && (
              <button ref={addRef} type="button" onClick={() => { setAdding(true); setEditing(null); }} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
                Add a machine
              </button>
            )}
          >
            <div ref={listRef}>
            {adding && (
              <div data-form="add">
                <AccountForm label="Add a machine" initial={NEW_DRAFT} editing={false} recipients={recipients} orgId={orgId}
                  onSave={add} onCancel={() => setAdding(false)} />
              </div>
            )}
            {accounts.length === 0 && !adding ? (
              <p className="text-archive">No machines yet.</p>
            ) : (
              <ul className="divide-y divide-lichen">
                {accounts.map((account) => editing === account.self_check_account_id ? (
                  <li key={account.self_check_account_id} data-account={account.self_check_account_id} className="py-4">
                    <AccountForm label={`Change ${account.name}`} initial={draftOf(account)} editing recipients={recipients}
                      orgId={orgId} onSave={(input) => save(account, input)} onCancel={() => setEditing(null)} />
                  </li>
                ) : (
                  <AccountCard
                    key={account.self_check_account_id}
                    account={account}
                    onEdit={() => { setLast(account.self_check_account_id); setEditing(account.self_check_account_id); setAdding(false); }}
                    onPassword={() => setRenewing(account)}
                    onRemove={() => setRemoving(account)}
                  />
                ))}
              </ul>
            )}
            </div>
          </Section>
        </>
      )}
      <ConfirmDialog
        isOpen={renewing !== null}
        onClose={() => setRenewing(null)}
        onConfirm={() => void newPassword()}
        title={renewing ? `A new password for ${renewing.name}?` : 'A new password?'}
        message="The old password stops working at once: the machine can't sign in again until it has the new one."
        confirmText="Make a new password"
        confirmStyle="danger"
      />
      <ConfirmDialog
        isOpen={removing !== null}
        onClose={() => setRemoving(null)}
        onConfirm={() => void remove()}
        title={removing ? `Remove ${removing.name}?` : 'Remove this machine?'}
        message="It can't sign in again, and one signed in is disconnected. Loans made at it stay, without its name."
        confirmText="Remove"
        confirmStyle="danger"
      />
    </div>
  );
}
