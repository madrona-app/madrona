import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, Users } from 'lucide-react';
import {
  createLibraryName,
  deleteLibraryName,
  getLibraryName,
  getLibraryNames,
  NAME_TYPES,
  nameTypeLabel,
  updateLibraryName,
  type LibraryName,
  type LibraryNameInput,
  type NameType,
} from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { SlideOver } from '../../components/ui/SlideOver';
import ConfirmDialog from '../../components/ConfirmDialog';

const LIMIT = 25;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;
const orNull = (s: string) => (s.trim() ? s.trim() : null);

interface Draft {
  heading: string;
  name_type: NameType;
  dates: string;
  variant_forms: string;
  lcnaf_id: string;
  viaf_id: string;
  notes: string;
}

const emptyDraft: Draft = { heading: '', name_type: 'personal', dates: '', variant_forms: '', lcnaf_id: '', viaf_id: '', notes: '' };

const toDraft = (n: LibraryName): Draft => ({
  heading: n.heading,
  name_type: n.name_type,
  dates: n.dates ?? '',
  variant_forms: (n.variant_forms ?? []).join('\n'),
  lcnaf_id: n.lcnaf_id ?? '',
  viaf_id: n.viaf_id ?? '',
  notes: n.notes ?? '',
});

const toInput = (d: Draft): LibraryNameInput => ({
  heading: d.heading.trim(),
  name_type: d.name_type,
  dates: orNull(d.dates),
  variant_forms: d.variant_forms.split('\n').map((v) => v.trim()).filter(Boolean),
  lcnaf_id: orNull(d.lcnaf_id),
  viaf_id: orNull(d.viaf_id),
  notes: orNull(d.notes),
});

function NameForm({
  orgId, editing, onSaved, onDeleted, canDelete,
}: {
  orgId: string;
  editing: LibraryName | null;
  onSaved: (name: LibraryName, created: boolean) => void;
  onDeleted: (name: LibraryName) => void;
  canDelete: boolean;
}) {
  const id = useId();
  const [draft, setDraft] = useState<Draft>(editing ? toDraft(editing) : emptyDraft);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const set = (key: keyof Draft) => (value: string) => setDraft((d) => ({ ...d, [key]: value }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!draft.heading.trim()) {
      setError('Enter a heading.');
      return;
    }
    setSaving(true);
    try {
      const saved = editing
        ? await updateLibraryName(orgId, editing.name_id, toInput(draft))
        : await createLibraryName(orgId, toInput(draft));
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
      await deleteLibraryName(orgId, editing.name_id);
      onDeleted(editing);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const text = (key: keyof Draft, label: string, hint?: string) => (
    <div>
      <label htmlFor={`${id}-${key}`} className="block text-sm font-medium text-ink mb-1">{label}</label>
      <input
        id={`${id}-${key}`}
        value={draft[key]}
        onChange={(e) => set(key)(e.target.value)}
        aria-describedby={hint ? `${id}-${key}-hint` : undefined}
        className={fieldClass}
      />
      {hint && <p id={`${id}-${key}-hint`} className="text-xs text-archive mt-1">{hint}</p>}
    </div>
  );

  return (
    <form onSubmit={(e) => void submit(e)} className="space-y-4" aria-label={editing ? `Edit ${editing.heading}` : 'New name'}>
      {error && (
        <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}
      {text('heading', 'Heading', 'The authorized form, surname first for a person: Keller, Helen, 1880-1968.')}
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-type`} className="block text-sm font-medium text-ink mb-1">Type</label>
          <select id={`${id}-type`} value={draft.name_type} onChange={(e) => set('name_type')(e.target.value)} className={fieldClass}>
            {NAME_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </select>
        </div>
        {text('dates', 'Dates')}
      </div>
      <div>
        <label htmlFor={`${id}-variants`} className="block text-sm font-medium text-ink mb-1">Other forms of the name</label>
        <textarea
          id={`${id}-variants`}
          rows={3}
          value={draft.variant_forms}
          onChange={(e) => set('variant_forms')(e.target.value)}
          aria-describedby={`${id}-variants-hint`}
          className={fieldClass}
        />
        <p id={`${id}-variants-hint`} className="text-xs text-archive mt-1">One per line. Searching finds the name by any of them.</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        {text('lcnaf_id', 'LC name authority ID', 'For example n79005614.')}
        {text('viaf_id', 'VIAF ID')}
      </div>
      <div>
        <label htmlFor={`${id}-notes`} className="block text-sm font-medium text-ink mb-1">Notes</label>
        <textarea id={`${id}-notes`} rows={3} value={draft.notes} onChange={(e) => set('notes')(e.target.value)} className={fieldClass} />
      </div>
      <div className="flex flex-wrap gap-3 pt-2">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Saving…' : editing ? 'Save name' : 'Add name'}
        </button>
        {editing && canDelete && (
          <button type="button" onClick={() => setConfirmDelete(true)} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>
            Delete name
          </button>
        )}
      </div>
      {editing && (
        <ConfirmDialog
          isOpen={confirmDelete}
          onClose={() => setConfirmDelete(false)}
          onConfirm={() => void remove()}
          title={`Delete ${editing.heading}?`}
          message={editing.record_count
            ? `This name is on ${plural(editing.record_count, 'record', 'records')}, so it cannot be deleted until it is removed from them.`
            : 'The heading will be deleted from the name list.'}
          confirmText="Delete name"
          confirmStyle="danger"
        />
      )}
    </form>
  );
}

export default function LibraryNamesPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [nameType, setNameType] = useState('');
  const [offset, setOffset] = useState(0);
  const [panel, setPanel] = useState<{ mode: 'new' } | { mode: 'edit'; name: LibraryName } | null>(null);
  const [announcement, setAnnouncement] = useState('');
  const newButtonRef = useRef<HTMLButtonElement>(null);
  const canCreate = hasPermission('library.create');
  const canEdit = hasPermission('library.edit');
  const canDelete = hasPermission('library.delete');
  const editParam = searchParams.get('edit');

  useEffect(() => {
    const t = setTimeout(() => { setDebounced(search.trim()); setOffset(0); }, 300);
    return () => clearTimeout(t);
  }, [search]);

  // ?edit=<name_id> opens that name, as linked from a record's name list.
  useEffect(() => {
    if (!orgId || !editParam) return;
    let cancelled = false;
    getLibraryName(orgId, editParam)
      .then((name) => { if (!cancelled) setPanel({ mode: 'edit', name }); })
      .catch(() => { if (!cancelled) setAnnouncement('That name was not found.'); });
    return () => { cancelled = true; };
  }, [orgId, editParam]);

  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ['library-names', orgId, debounced, nameType, offset],
    queryFn: () => getLibraryNames(orgId!, { q: debounced || undefined, name_type: nameType || undefined, limit: LIMIT, offset }),
    enabled: !!orgId,
    placeholderData: keepPreviousData,
  });

  const names = data?.items ?? [];
  const total = data?.total ?? 0;
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + LIMIT, total);
  const filtered = !!debounced || !!nameType;

  const closePanel = () => {
    setPanel(null);
    if (editParam) {
      const next = new URLSearchParams(searchParams);
      next.delete('edit');
      setSearchParams(next, { replace: true });
    }
  };

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['library-names', orgId] });

  let status = '';
  if (data && !isFetching) {
    status = filtered
      ? `${plural(total, 'name matches', 'names match')}${debounced ? ` “${debounced}”` : ''}.`
      : `${plural(total, 'name', 'names')}.`;
  }

  return (
    <div className="max-w-6xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-3">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true">
              <Users size={28} className="text-bark" />
            </div>
            <div>
              <h1 className="text-2xl font-semibold text-ink">Names</h1>
              <p className="text-sm text-archive mt-0.5">{data ? plural(total, 'name', 'names') : 'Loading…'}</p>
            </div>
          </div>
          {canCreate && (
            <button
              type="button"
              ref={newButtonRef}
              onClick={() => setPanel({ mode: 'new' })}
              className={`btn btn-secondary flex items-center gap-2 min-h-[44px] ${focusRing}`}
            >
              <Plus size={18} aria-hidden="true" />
              New name
            </button>
          )}
        </div>
        <p className="text-sm text-archive leading-relaxed">
          The library&apos;s name authority file: the people, families, organizations and meetings named on
          library records, each in its authorized form, with its Library of Congress identifier when it has one.
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{announcement || status}</p>

      <div role="search" aria-label="Names" className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6 grid gap-4 sm:grid-cols-[2fr_1fr]">
        <div>
          <label htmlFor={`${uid}-search`} className="block text-sm font-medium text-ink mb-1">Search names</label>
          <input
            id={`${uid}-search`}
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-describedby={`${uid}-search-hint`}
            className={fieldClass}
          />
          <p id={`${uid}-search-hint`} className="text-xs text-archive mt-1">
            Matches the heading or another form of the name, or an LC or VIAF identifier.
          </p>
        </div>
        <div>
          <label htmlFor={`${uid}-type`} className="block text-sm font-medium text-ink mb-1">Type</label>
          <select id={`${uid}-type`} value={nameType} onChange={(e) => { setNameType(e.target.value); setOffset(0); }} className={fieldClass}>
            <option value="">All types</option>
            {NAME_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </select>
        </div>
      </div>

      {isLoading && !data ? (
        <div className="flex items-center justify-center min-h-[20vh]"><MadronaLoader label="Loading names…" /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load names: {(error as Error).message}
        </p>
      ) : names.length === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
          <h2 className="text-lg font-medium text-forest">{filtered ? 'No names match' : 'No names yet'}</h2>
        </div>
      ) : (
        <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
          <table className="w-full">
            <caption className="sr-only">Names by heading{total > LIMIT ? `, showing ${first} to ${last} of ${total}` : ''}</caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Heading</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Type</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">LC identifier</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Records</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {names.map((n) => (
                <tr key={n.name_id} className="align-top">
                  <th scope="row" className="px-4 py-3 text-left font-normal">
                    <button
                      type="button"
                      onClick={() => setPanel({ mode: 'edit', name: n })}
                      className={`text-left text-bark hover:text-copper-dark font-medium rounded ${focusRing}`}
                    >
                      {n.heading}
                    </button>
                    {n.dates && <div className="text-sm text-archive">{n.dates}</div>}
                  </th>
                  <td className="px-4 py-3 text-ink">{nameTypeLabel(n.name_type)}</td>
                  <td className="px-4 py-3 text-ink">{n.lcnaf_id || <span className="text-archive">None</span>}</td>
                  <td className="px-4 py-3 text-ink">{formatNumber(n.record_count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {data && total > LIMIT && (
        <nav aria-label="Name pages" className="mt-6 flex items-center justify-between">
          <p className="text-sm text-archive">Showing {first} to {last} of {formatNumber(total)}</p>
          <div className="flex gap-2">
            <button type="button" onClick={() => setOffset(Math.max(0, offset - LIMIT))} disabled={offset === 0} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
              Previous page
            </button>
            <button type="button" onClick={() => setOffset(offset + LIMIT)} disabled={offset + LIMIT >= total} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
              Next page
            </button>
          </div>
        </nav>
      )}

      <SlideOver
        isOpen={!!panel}
        onClose={closePanel}
        title={panel?.mode === 'edit' ? panel.name.heading : 'New name'}
        subtitle={panel?.mode === 'edit' ? plural(panel.name.record_count, 'record', 'records') : undefined}
        width="lg"
      >
        {panel && (panel.mode === 'new' || canEdit) && (
          <NameForm
            key={panel.mode === 'edit' ? panel.name.name_id : 'new'}
            orgId={orgId!}
            editing={panel.mode === 'edit' ? panel.name : null}
            canDelete={canDelete}
            onSaved={(saved, created) => {
              void invalidate();
              setAnnouncement(created ? `Added ${saved.heading}.` : `Saved ${saved.heading}.`);
              closePanel();
            }}
            onDeleted={(deleted) => {
              void invalidate();
              setAnnouncement(`Deleted ${deleted.heading}.`);
              closePanel();
            }}
          />
        )}
        {panel?.mode === 'edit' && !canEdit && (
          <dl className="space-y-3 text-sm">
            <div><dt className="font-medium text-ink">Type</dt><dd>{nameTypeLabel(panel.name.name_type)}</dd></div>
            {panel.name.dates && <div><dt className="font-medium text-ink">Dates</dt><dd>{panel.name.dates}</dd></div>}
            {panel.name.lcnaf_id && <div><dt className="font-medium text-ink">LC identifier</dt><dd>{panel.name.lcnaf_id}</dd></div>}
            {panel.name.variant_forms?.length ? (
              <div><dt className="font-medium text-ink">Other forms</dt><dd>{panel.name.variant_forms.join('; ')}</dd></div>
            ) : null}
          </dl>
        )}
      </SlideOver>
    </div>
  );
}
