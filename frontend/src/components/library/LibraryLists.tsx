/**
 * The library's own short lists, each kept the same way: material types and
 * loan types (LibraryTypesPage), and patron categories
 * (LibraryPatronCategoriesPage). A section lists one of them with how many
 * copies, or patrons, have each entry; a form adds or changes an entry. An
 * entry in use cannot be deleted; it can be marked not in use, which stops it
 * being offered. What each list is called and counts is in libraryListKinds.ts.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Plus } from 'lucide-react';
import {
  createLibraryType,
  deleteLibraryType,
  getLibraryTypes,
  updateLibraryType,
  type LibraryType,
  type LibraryTypeInput,
} from '../../lib/api/library';
import { formatHoldLimit, formatPeriod, userKind, type ListKind } from './libraryListKinds';
import { formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../ui/MadronaLoader';
import ConfirmDialog from '../ConfirmDialog';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

const orNull = (s: string) => (s.trim() ? s.trim() : null);

interface Draft {
  name: string;
  code: string;
  description: string;
  sort_order: string;
  is_active: boolean;
  registration_months: string;
  associated: boolean;
  max_holds: string;
}

export function ListEntryForm({
  orgId, list, editing, canDelete, onSaved, onDeleted,
}: {
  orgId: string;
  list: ListKind;
  editing: LibraryType | null;
  canDelete: boolean;
  onSaved: (saved: LibraryType, created: boolean) => void;
  onDeleted: (deleted: LibraryType) => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState<Draft>(editing ? {
    name: editing.name, code: editing.code ?? '', description: editing.description ?? '',
    sort_order: String(editing.sort_order), is_active: editing.is_active,
    registration_months: editing.registration_months ? String(editing.registration_months) : '',
    associated: !!editing.associated,
    max_holds: editing.max_holds ? String(editing.max_holds) : '',
  } : {
    name: '', code: '', description: '', sort_order: '0', is_active: true, registration_months: '', associated: false,
    max_holds: '',
  });
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const nameRef = useRef<HTMLInputElement>(null);
  const periodRef = useRef<HTMLInputElement>(null);
  const holdsRef = useRef<HTMLInputElement>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!draft.name.trim()) {
      setError('Enter a name.');
      nameRef.current?.focus();
      return;
    }
    const order = Number.parseInt(draft.sort_order || '0', 10);
    if (Number.isNaN(order) || order < 0) {
      setError('Order must be a whole number, 0 or more.');
      return;
    }
    const input: LibraryTypeInput = {
      name: draft.name.trim(), code: orNull(draft.code), description: orNull(draft.description),
      sort_order: order, is_active: draft.is_active,
    };
    if (list.hasPeriod) {
      const months = draft.registration_months.trim() ? Number(draft.registration_months) : null;
      if (months !== null && (!Number.isInteger(months) || months < 1 || months > 1200)) {
        setError('A registration lasts a whole number of months, from 1 to 1200, or leave it empty.');
        periodRef.current?.focus();
        return;
      }
      input.registration_months = months;
    }
    if (list.hasAssociation) input.associated = draft.associated;
    if (list.hasHoldLimit) {
      const holds = draft.max_holds.trim() ? Number(draft.max_holds) : null;
      if (holds !== null && (!Number.isInteger(holds) || holds < 1 || holds > 1000)) {
        setError('Holds at once is a whole number from 1 to 1000, or leave it empty.');
        holdsRef.current?.focus();
        return;
      }
      input.max_holds = holds;
    }
    setSaving(true);
    try {
      const saved = editing
        ? await updateLibraryType(orgId, list.kind, editing.id, input)
        : await createLibraryType(orgId, list.kind, input);
      onSaved(saved, !editing);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!editing) return;
    setConfirmDelete(false);
    setError('');
    try {
      await deleteLibraryType(orgId, list.kind, editing.id);
      onDeleted(editing);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const inUse = editing ? list.count(editing) : 0;

  return (
    <form noValidate onSubmit={(e) => void submit(e)} className="space-y-4" aria-label={editing ? `Edit ${editing.name}` : `New ${list.noun}`}>
      {error && (
        <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}
      <div>
        <label htmlFor={`${id}-name`} className="block text-sm font-medium text-ink mb-1">Name</label>
        <input
          id={`${id}-name`}
          ref={nameRef}
          value={draft.name}
          onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))}
          aria-describedby={`${id}-name-hint`}
          className={fieldClass}
        />
        <p id={`${id}-name-hint`} className="text-xs text-archive mt-1">{list.examples} Unique in the library.</p>
      </div>
      {list.hasPeriod && (
        <div>
          <label htmlFor={`${id}-period`} className="block text-sm font-medium text-ink mb-1">Registration lasts (months)</label>
          <input
            id={`${id}-period`}
            ref={periodRef}
            type="number"
            min={1}
            max={1200}
            value={draft.registration_months}
            onChange={(e) => setDraft((d) => ({ ...d, registration_months: e.target.value }))}
            aria-describedby={`${id}-period-hint`}
            className={`${fieldClass} sm:max-w-[12rem]`}
          />
          <p id={`${id}-period-hint`} className="text-xs text-archive mt-1">
            A new registration ends this many months after it starts, and renewing adds it again. Leave empty if registrations don&apos;t end. A change applies from now on; no end date already set moves.
          </p>
        </div>
      )}
      {list.hasAssociation && (
        <div>
          <div className="flex items-center gap-2">
            <input
              id={`${id}-associated`}
              type="checkbox"
              checked={draft.associated}
              onChange={(e) => setDraft((d) => ({ ...d, associated: e.target.checked }))}
              aria-describedby={`${id}-associated-hint`}
              className="h-5 w-5"
            />
            <label htmlFor={`${id}-associated`} className="text-sm text-ink">
              Its patrons belong to the library or its parent organization
            </label>
          </div>
          <p id={`${id}-associated-hint`} className="text-xs text-archive mt-1">
            Such as staff, students or members. Reading-room statistics count them as internal users and everyone else as external.
          </p>
        </div>
      )}
      {list.hasHoldLimit && (
        <div>
          <label htmlFor={`${id}-holds`} className="block text-sm font-medium text-ink mb-1">Holds at once</label>
          <input
            id={`${id}-holds`}
            ref={holdsRef}
            type="number"
            min={1}
            max={1000}
            value={draft.max_holds}
            onChange={(e) => setDraft((d) => ({ ...d, max_holds: e.target.value }))}
            aria-describedby={`${id}-holds-hint`}
            className={`${fieldClass} sm:max-w-[12rem]`}
          />
          <p id={`${id}-holds-hint`} className="text-xs text-archive mt-1">
            How many holds its patrons may have open at once. Leave empty for no limit.
          </p>
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-code`} className="block text-sm font-medium text-ink mb-1">Code</label>
          <input
            id={`${id}-code`}
            value={draft.code}
            onChange={(e) => setDraft((d) => ({ ...d, code: e.target.value }))}
            aria-describedby={`${id}-code-hint`}
            className={fieldClass}
          />
          <p id={`${id}-code-hint`} className="text-xs text-archive mt-1">Short form for labels and exports, unique in the library.</p>
        </div>
        <div>
          <label htmlFor={`${id}-order`} className="block text-sm font-medium text-ink mb-1">Order</label>
          <input
            id={`${id}-order`}
            type="number"
            min={0}
            value={draft.sort_order}
            onChange={(e) => setDraft((d) => ({ ...d, sort_order: e.target.value }))}
            aria-describedby={`${id}-order-hint`}
            className={fieldClass}
          />
          <p id={`${id}-order-hint`} className="text-xs text-archive mt-1">Lower comes first in lists.</p>
        </div>
      </div>
      <div>
        <label htmlFor={`${id}-description`} className="block text-sm font-medium text-ink mb-1">Description</label>
        <textarea
          id={`${id}-description`}
          rows={3}
          value={draft.description}
          onChange={(e) => setDraft((d) => ({ ...d, description: e.target.value }))}
          className={fieldClass}
        />
      </div>
      <div className="flex items-center gap-2">
        <input
          id={`${id}-active`}
          type="checkbox"
          checked={draft.is_active}
          onChange={(e) => setDraft((d) => ({ ...d, is_active: e.target.checked }))}
          className="h-5 w-5"
        />
        <label htmlFor={`${id}-active`} className="text-sm text-ink">In use (offered when {list.offeredWhen})</label>
      </div>
      <div className="flex flex-wrap gap-3 pt-2">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Saving…' : editing ? `Save ${list.noun}` : `Add ${list.noun}`}
        </button>
        {editing && canDelete && (
          <button type="button" onClick={() => setConfirmDelete(true)} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>
            Delete {list.noun}
          </button>
        )}
      </div>
      {editing && (
        <ConfirmDialog
          isOpen={confirmDelete}
          onClose={() => setConfirmDelete(false)}
          onConfirm={() => void remove()}
          title={`Delete ${editing.name}?`}
          message={inUse
            ? `${list.countHave(inUse)} it, so it cannot be deleted. Give them another ${list.noun} first, or mark it not in use.`
            : `The ${list.noun} will be deleted.`}
          confirmText={`Delete ${list.noun}`}
          confirmStyle="danger"
        />
      )}
    </form>
  );
}

/** Read-only details, for someone who may look but not change. */
export function ListEntryDetails({ list, entry }: { list: ListKind; entry: LibraryType }) {
  return (
    <dl className="space-y-3 text-sm">
      <div><dt className="font-medium text-ink">Code</dt><dd>{entry.code || 'None'}</dd></div>
      {list.hasPeriod && (
        <div><dt className="font-medium text-ink">Registration lasts</dt><dd>{formatPeriod(entry.registration_months)}</dd></div>
      )}
      {list.hasAssociation && (
        <div><dt className="font-medium text-ink">Counted as</dt><dd>{userKind(entry.associated)} users</dd></div>
      )}
      {list.hasHoldLimit && (
        <div><dt className="font-medium text-ink">Holds</dt><dd>{formatHoldLimit(entry.max_holds)}</dd></div>
      )}
      <div><dt className="font-medium text-ink">{list.countLabel}</dt><dd>{formatNumber(list.count(entry))}</dd></div>
      <div><dt className="font-medium text-ink">In use</dt><dd>{entry.is_active ? 'Yes' : 'No'}</dd></div>
      {entry.description && <div><dt className="font-medium text-ink">Description</dt><dd>{entry.description}</dd></div>}
    </dl>
  );
}

export function ListSection({
  orgId, list, includeInactive, onOpen,
}: {
  orgId: string;
  list: ListKind;
  includeInactive: boolean;
  onOpen: (entry: LibraryType | null) => void;
}) {
  const { hasPermission } = usePermissions();
  const id = useId();
  const canCreate = hasPermission(list.permissions.create);
  const { data, isLoading, error } = useQuery({
    queryKey: ['library-types', orgId, list.kind, includeInactive ? 'all' : 'active'],
    queryFn: () => getLibraryTypes(orgId, list.kind, { include_inactive: includeInactive }),
  });
  const entries = data?.items ?? [];

  return (
    <section aria-labelledby={`${id}-heading`} className="bg-parchment border border-lichen rounded-lg p-6 mb-4">
      <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3 mb-3">
        <div>
          <h2 id={`${id}-heading`} className="text-lg font-semibold text-forest">{list.heading}</h2>
          <p className="text-sm text-archive mt-0.5">{list.about}</p>
        </div>
        {canCreate && (
          <button type="button" onClick={() => onOpen(null)} className={`btn btn-secondary flex items-center gap-2 min-h-[44px] shrink-0 ${focusRing}`}>
            <Plus size={18} aria-hidden="true" />
            New {list.noun}
          </button>
        )}
      </div>
      {isLoading && !data ? (
        <div className="flex items-center justify-center min-h-[10vh]"><MadronaLoader label={`Loading ${list.heading.toLowerCase()}…`} /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load {list.heading.toLowerCase()}: {(error as Error).message}
        </p>
      ) : entries.length === 0 ? (
        <p className="text-sm text-archive">No {list.heading.toLowerCase()} yet. {list.examples}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full">
            <caption className="sr-only">{list.heading}</caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Name</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Code</th>
                {list.hasPeriod && <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Registration lasts</th>}
                {list.hasAssociation && <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Counted as</th>}
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">{list.countLabel}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {entries.map((t) => (
                <tr key={t.id} className="align-top">
                  <th scope="row" className="px-4 py-3 text-left font-normal">
                    <button
                      type="button"
                      onClick={() => onOpen(t)}
                      aria-label={`${t.name}${t.is_active ? '' : ', not in use'}`}
                      className={`text-left text-copper-dark hover:text-ink font-medium rounded ${focusRing}`}
                    >
                      {t.name}
                    </button>
                    {!t.is_active && <span className="ml-2 text-sm text-archive">Not in use</span>}
                    {t.description && <p className="text-sm text-archive mt-0.5">{t.description}</p>}
                  </th>
                  <td className="px-4 py-3 text-ink">{t.code || <span className="text-archive">None</span>}</td>
                  {list.hasPeriod && <td className="px-4 py-3 text-ink">{formatPeriod(t.registration_months)}</td>}
                  {list.hasAssociation && <td className="px-4 py-3 text-ink">{userKind(t.associated)}</td>}
                  <td className="px-4 py-3 text-ink">{formatNumber(list.count(t))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
