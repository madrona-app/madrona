/**
 * LibraryPatronPage — register a patron, or see and change one.
 *
 * Routes: /organizations/:orgId/library/patrons/new
 *         /organizations/:orgId/library/patrons/:patronId
 *
 * Who the patron is, how to reach them, what they are researching, and their
 * registration: its category, when it started and ends, when staff saw proof
 * of who they are, and when they agreed to the library's rules. A new
 * registration in a category with a registration period ends that many months
 * after it starts (filled in, and can be changed or cleared); renewing adds
 * the period again. Seeing a patron takes library.patrons.view, changing one
 * library.patrons.edit, deleting one library.patrons.delete.
 *
 * Below the registration are the patron's blocks (PatronBlocks), which stop
 * them placing requests, being handed anything or borrowing while one is in
 * force, the copies they have on loan, and their reading-room requests.
 */
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode, type Ref } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, IdCard, RefreshCw } from 'lucide-react';
import {
  createLibraryPatron,
  deleteLibraryPatron,
  getLibraryPatron,
  getLibraryTypes,
  renewLibraryPatron,
  updateLibraryPatron,
  type LibraryPatron,
  type LibraryPatronInput,
} from '../../lib/api/library';
import { formatDayShort } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import ConfirmDialog from '../../components/ConfirmDialog';
import PatronBlocks from '../../components/library/PatronBlocks';
import PatronHolds from '../../components/library/PatronHolds';
import PatronLoans from '../../components/library/PatronLoans';
import PatronRequests from '../../components/library/PatronRequests';
import { formatPeriod } from '../../components/library/libraryListKinds';
import { addMonths, today } from '../../lib/libraryDates';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

const FIELDS = [
  'family_name', 'given_names', 'card_number', 'email', 'phone', 'address', 'affiliation', 'research_topic',
  'category_id', 'registered_on', 'expires_on', 'identity_checked_on', 'rules_accepted_on', 'notes',
] as const;
type Field = (typeof FIELDS)[number];
type Draft = Record<Field, string>;

const orNull = (s: string) => (s.trim() ? s.trim() : null);

const toDraft = (p: LibraryPatron | null): Draft => {
  const draft = Object.fromEntries(FIELDS.map((f) => [f, ''])) as Draft;
  if (!p) return { ...draft, registered_on: today() };
  for (const f of FIELDS) draft[f] = (p[f] as string | null) ?? '';
  return draft;
};

const toInput = (d: Draft): LibraryPatronInput =>
  Object.fromEntries(FIELDS.map((f) => [f, orNull(d[f])])) as LibraryPatronInput;

function Group({ legend, children }: { legend: string; children: ReactNode }) {
  return (
    <fieldset className="bg-parchment border border-lichen rounded-lg p-6 mb-4">
      <legend className="px-1 text-lg font-semibold text-forest">{legend}</legend>
      <div className="grid gap-4 sm:grid-cols-2">{children}</div>
    </fieldset>
  );
}

function TextField({
  id, label, value, onChange, hint, type = 'text', wide = false, multiline = false, inputRef, autoComplete,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: string;
  type?: string;
  wide?: boolean;
  multiline?: boolean;
  inputRef?: Ref<HTMLInputElement>;
  autoComplete?: string;
}) {
  return (
    <div className={wide ? 'sm:col-span-2' : undefined}>
      <label htmlFor={id} className="block text-sm font-medium text-ink mb-1">{label}</label>
      {multiline ? (
        <textarea id={id} rows={3} value={value} onChange={(e) => onChange(e.target.value)} aria-describedby={hint ? `${id}-hint` : undefined} className={fieldClass} />
      ) : (
        <input
          id={id}
          ref={inputRef}
          type={type}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-describedby={hint ? `${id}-hint` : undefined}
          autoComplete={autoComplete}
          className={fieldClass}
        />
      )}
      {hint && <p id={`${id}-hint`} className="text-xs text-archive mt-1">{hint}</p>}
    </div>
  );
}

function Details({ patron }: { patron: LibraryPatron }) {
  const rows: [string, string | null][] = [
    ['Card number', patron.card_number],
    ['Email', patron.email],
    ['Phone', patron.phone],
    ['Address', patron.address],
    ['Affiliation', patron.affiliation],
    ['Research topic', patron.research_topic],
    ['Category', patron.category_name],
    ['Registered on', formatDayShort(patron.registered_on)],
    ['Registration ends', patron.expires_on ? formatDayShort(patron.expires_on) : 'Does not end'],
    ['Identity checked on', patron.identity_checked_on ? formatDayShort(patron.identity_checked_on) : null],
    ['Agreed to the rules on', patron.rules_accepted_on ? formatDayShort(patron.rules_accepted_on) : null],
    ['Staff notes', patron.notes],
  ];
  return (
    <dl className="bg-parchment border border-lichen rounded-lg p-6 grid gap-4 sm:grid-cols-2 text-sm">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt className="font-medium text-ink">{label}</dt>
          <dd className="whitespace-pre-line">{value || <span className="text-archive">None</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

function PatronForm({
  orgId, patron, onSaved,
}: {
  orgId: string;
  patron: LibraryPatron | null;
  onSaved: (saved: LibraryPatron, message: string) => void;
}) {
  const id = useId();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const canDelete = !!patron && hasPermission('library.patrons.delete');
  const [draft, setDraft] = useState<Draft>(() => toDraft(patron));
  // A new registration's end date follows its category and start until
  // someone types one.
  const [endChosen, setEndChosen] = useState(!!patron);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const familyRef = useRef<HTMLInputElement>(null);

  const { data: categories } = useQuery({
    queryKey: ['library-types', orgId, 'patron-categories', 'all'],
    queryFn: () => getLibraryTypes(orgId, 'patron-categories', { include_inactive: true }),
  });
  // Categories in use, and the patron's own even if it no longer is.
  const offered = (categories?.items ?? []).filter((c) => c.is_active || c.id === patron?.category_id);
  const categoryOf = (categoryId: string) => (categories?.items ?? []).find((c) => c.id === categoryId);
  const chosen = categoryOf(draft.category_id);

  /** A new registration's end date follows its category and start. */
  const withEnd = (next: Draft): Draft => {
    if (endChosen || !next.registered_on) return next;
    const months = categoryOf(next.category_id)?.registration_months;
    return { ...next, expires_on: months ? addMonths(next.registered_on, months) : '' };
  };
  const set = (field: Field) => (value: string) => setDraft((d) => {
    const next = { ...d, [field]: value };
    return field === 'category_id' || field === 'registered_on' ? withEnd(next) : next;
  });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!draft.family_name.trim()) {
      setError('Enter a family name.');
      familyRef.current?.focus();
      return;
    }
    if (draft.expires_on && draft.registered_on && draft.expires_on < draft.registered_on) {
      setError('The registration cannot end before it starts.');
      return;
    }
    setSaving(true);
    try {
      const saved = patron
        ? await updateLibraryPatron(orgId, patron.patron_id, toInput(draft))
        : await createLibraryPatron(orgId, toInput(draft));
      void queryClient.invalidateQueries({ queryKey: ['library-patrons', orgId] });
      void queryClient.invalidateQueries({ queryKey: ['library-types', orgId, 'patron-categories'] });
      if (patron) setDraft(toDraft(saved));
      onSaved(saved, patron ? `Saved ${saved.display_name}.` : `Registered ${saved.display_name}.`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const renew = async () => {
    if (!patron) return;
    setError('');
    try {
      const renewed = await renewLibraryPatron(orgId, patron.patron_id);
      setDraft((d) => ({ ...d, expires_on: renewed.expires_on ?? '' }));
      void queryClient.invalidateQueries({ queryKey: ['library-patrons', orgId] });
      onSaved(renewed, `Renewed until ${formatDayShort(renewed.expires_on)}.`);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const remove = async () => {
    if (!patron) return;
    setConfirmDelete(false);
    setError('');
    try {
      await deleteLibraryPatron(orgId, patron.patron_id);
      void queryClient.invalidateQueries({ queryKey: ['library-patrons', orgId] });
      void queryClient.invalidateQueries({ queryKey: ['library-types', orgId, 'patron-categories'] });
      navigate(`/organizations/${orgId}/library/patrons`, { state: { announcement: `Deleted ${patron.display_name}.` } });
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const period = patron?.category_registration_months;
  const endHint = chosen?.registration_months
    ? `${chosen.name} registrations last ${formatPeriod(chosen.registration_months).toLowerCase()}. Empty: it does not end.`
    : 'Empty: it does not end.';

  return (
    <form noValidate onSubmit={(e) => void submit(e)} aria-label={patron ? `Edit ${patron.display_name}` : 'Register patron'}>
      {error && (
        <p role="alert" className="mb-4 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}
      <Group legend="Who they are">
        <TextField id={`${id}-family`} label="Family name" value={draft.family_name} onChange={set('family_name')} inputRef={familyRef} autoComplete="off" />
        <TextField id={`${id}-given`} label="Given names" value={draft.given_names} onChange={set('given_names')} autoComplete="off" />
        <TextField
          id={`${id}-card`}
          label="Card number"
          value={draft.card_number}
          onChange={set('card_number')}
          hint="The number on their library card, unique in the library."
          autoComplete="off"
        />
      </Group>
      <Group legend="How to reach them">
        <TextField id={`${id}-email`} label="Email" type="email" value={draft.email} onChange={set('email')} autoComplete="off" />
        <TextField id={`${id}-phone`} label="Phone" type="tel" value={draft.phone} onChange={set('phone')} autoComplete="off" />
        <TextField id={`${id}-address`} label="Address" value={draft.address} onChange={set('address')} wide multiline />
      </Group>
      <Group legend="Their research">
        <TextField
          id={`${id}-affiliation`}
          label="Affiliation"
          value={draft.affiliation}
          onChange={set('affiliation')}
          hint="A university, society or employer, if they gave one."
        />
        <TextField id={`${id}-topic`} label="Research topic" value={draft.research_topic} onChange={set('research_topic')} wide multiline />
      </Group>
      <Group legend="Registration">
        <div>
          <label htmlFor={`${id}-category`} className="block text-sm font-medium text-ink mb-1">Category</label>
          <select id={`${id}-category`} value={draft.category_id} onChange={(e) => set('category_id')(e.target.value)} aria-describedby={`${id}-category-hint`} className={fieldClass}>
            <option value="">None</option>
            {offered.map((c) => (
              <option key={c.id} value={c.id}>{c.is_active ? c.name : `${c.name} (not in use)`}</option>
            ))}
          </select>
          <p id={`${id}-category-hint`} className="text-xs text-archive mt-1">
            <Link to={`/organizations/${orgId}/library/patrons/categories`} className={`text-bark hover:text-copper-dark underline rounded ${focusRing}`}>
              Patron categories
            </Link>{' '}
            are the library&apos;s own list.
          </p>
        </div>
        <TextField id={`${id}-registered`} label="Registered on" type="date" value={draft.registered_on} onChange={set('registered_on')} />
        <TextField
          id={`${id}-expires`}
          label="Registration ends"
          type="date"
          value={draft.expires_on}
          onChange={(value) => { setEndChosen(true); set('expires_on')(value); }}
          hint={endHint}
        />
        <TextField
          id={`${id}-identity`}
          label="Identity checked on"
          type="date"
          value={draft.identity_checked_on}
          onChange={set('identity_checked_on')}
          hint="The day staff saw proof of who they are. The document itself is not kept."
        />
        <TextField
          id={`${id}-rules`}
          label="Agreed to the rules on"
          type="date"
          value={draft.rules_accepted_on}
          onChange={set('rules_accepted_on')}
          hint="The day they agreed to the library's rules for its readers."
        />
      </Group>
      <Group legend="Staff notes">
        <TextField
          id={`${id}-notes`}
          label="Notes"
          value={draft.notes}
          onChange={set('notes')}
          wide
          multiline
          hint="For staff only; never shown to the patron."
        />
      </Group>
      <div className="flex flex-wrap gap-3">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Saving…' : patron ? 'Save patron' : 'Register patron'}
        </button>
        {patron?.expires_on && period ? (
          <button type="button" onClick={() => void renew()} className={`btn btn-secondary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
            <RefreshCw size={18} aria-hidden="true" />
            Renew for {formatPeriod(period).toLowerCase()}
          </button>
        ) : null}
        {canDelete && (
          <button type="button" onClick={() => setConfirmDelete(true)} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>
            Delete patron
          </button>
        )}
      </div>
      {patron && (
        <ConfirmDialog
          isOpen={confirmDelete}
          onClose={() => setConfirmDelete(false)}
          onConfirm={() => void remove()}
          title={`Delete ${patron.display_name}?`}
          message="Everything kept about them is deleted. Their history keeps only that they were registered and changed, by whom and when, and their past reading-room requests stay, without them, for the statistics. A patron with open requests can't be deleted until those are finished or cancelled."
          confirmText="Delete patron"
          confirmStyle="danger"
        />
      )}
    </form>
  );
}

export default function LibraryPatronPage() {
  const { orgId, patronId } = useParams<{ orgId: string; patronId?: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const isNew = !patronId;
  const canEdit = hasPermission('library.patrons.edit');
  const [announcement, setAnnouncement] = useState('');
  const carried = (location.state as { announcement?: string } | null)?.announcement;

  // Said after registering, which opens the new patron's own page: a
  // moment after it appears, so screen readers notice the change.
  useEffect(() => {
    if (!carried) return undefined;
    const t = setTimeout(() => setAnnouncement(carried), 50);
    return () => clearTimeout(t);
  }, [carried]);

  const { data: patron, isLoading, error } = useQuery({
    queryKey: ['library-patron', orgId, patronId],
    queryFn: () => getLibraryPatron(orgId!, patronId!),
    enabled: !!orgId && !isNew,
  });

  if (!orgId) return null;
  const list = `/organizations/${orgId}/library/patrons`;

  const saved = (next: LibraryPatron, message: string) => {
    queryClient.setQueryData(['library-patron', orgId, next.patron_id], next);
    if (isNew) navigate(`${list}/${next.patron_id}`, { replace: true, state: { announcement: message } });
    else setAnnouncement(message);
  };

  let body: ReactNode;
  if (!isNew && isLoading) {
    body = <div className="flex items-center justify-center min-h-[20vh]"><MadronaLoader label="Loading patron…" /></div>;
  } else if (!isNew && (error || !patron)) {
    body = (
      <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
        Could not load the patron: {(error as Error | null)?.message ?? 'not found'}
      </p>
    );
  } else if (canEdit) {
    body = <PatronForm key={patron?.patron_id ?? 'new'} orgId={orgId} patron={patron ?? null} onSaved={saved} />;
  } else if (patron) {
    body = <Details patron={patron} />;
  } else {
    body = <p role="alert" className="text-semantic-error">You may not register patrons.</p>;
  }

  return (
    <div className="max-w-4xl mx-auto">
      <Link to={list} className={`inline-flex items-center gap-1 text-sm text-bark hover:text-copper-dark mb-3 rounded ${focusRing}`}>
        <ArrowLeft size={16} aria-hidden="true" />
        All patrons
      </Link>
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex items-center gap-4 min-w-0">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true">
            <IdCard size={28} className="text-bark" />
          </div>
          <div>
            <h1 className="text-2xl font-semibold text-ink">{isNew ? 'Register patron' : patron?.display_name ?? 'Patron'}</h1>
            {patron && (
              <p className="text-sm text-archive mt-0.5">
                {[patron.category_name, patron.card_number && `Card ${patron.card_number}`].filter(Boolean).join(' · ') || 'No category or card'}
                {' · '}
                {patron.status === 'expired'
                  ? <span className="text-semantic-error">Registration ended {formatDayShort(patron.expires_on)}</span>
                  : patron.expires_on ? `Registered until ${formatDayShort(patron.expires_on)}` : 'Registration does not end'}
                {patron.blocked && (
                  <>
                    {' · '}
                    <span className="text-semantic-error font-medium">Blocked</span>
                  </>
                )}
              </p>
            )}
          </div>
        </div>
      </div>
      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>
      {body}
      {patron && (
        <PatronBlocks orgId={orgId} patronId={patron.patron_id} patronName={patron.display_name} canEdit={canEdit} />
      )}
      {patron && hasPermission('library.circulation.view') && (
        <PatronLoans orgId={orgId} patronId={patron.patron_id} canLend={hasPermission('library.circulation.edit')} />
      )}
      {patron && hasPermission('library.circulation.view') && (
        <PatronHolds orgId={orgId} patronId={patron.patron_id} canPlace={hasPermission('library.circulation.edit')} />
      )}
      {patron && hasPermission('library.circulation.view') && (
        <PatronRequests orgId={orgId} patronId={patron.patron_id} canPlace={hasPermission('library.circulation.edit')} />
      )}
    </div>
  );
}
