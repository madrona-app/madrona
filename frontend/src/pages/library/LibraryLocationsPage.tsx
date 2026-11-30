import { useId, useRef, useState, type FormEvent } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { MapPin, Plus } from 'lucide-react';
import {
  createShelvingLocation,
  deleteShelvingLocation,
  getShelvingLocations,
  updateShelvingLocation,
  type ShelvingLocation,
  type ShelvingLocationInput,
} from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { SlideOver } from '../../components/ui/SlideOver';
import ConfirmDialog from '../../components/ConfirmDialog';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;
const orNull = (s: string) => (s.trim() ? s.trim() : null);

interface Draft {
  name: string;
  code: string;
  parent_id: string;
  sort_order: string;
  is_active: boolean;
  notes: string;
}

/** Ids of a location and everything under it: none of them can be its parent. */
function selfAndDescendants(all: ShelvingLocation[], rootId: string): Set<string> {
  const out = new Set([rootId]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const loc of all) {
      if (loc.parent_id && out.has(loc.parent_id) && !out.has(loc.location_id)) {
        out.add(loc.location_id);
        grew = true;
      }
    }
  }
  return out;
}

function LocationForm({
  orgId, editing, all, defaultParentId, onSaved, onDeleted, canDelete,
}: {
  orgId: string;
  editing: ShelvingLocation | null;
  all: ShelvingLocation[];
  defaultParentId?: string;
  onSaved: (loc: ShelvingLocation, created: boolean) => void;
  onDeleted: (loc: ShelvingLocation) => void;
  canDelete: boolean;
}) {
  const id = useId();
  const [draft, setDraft] = useState<Draft>(editing ? {
    name: editing.name, code: editing.code ?? '', parent_id: editing.parent_id ?? '',
    sort_order: String(editing.sort_order), is_active: editing.is_active, notes: editing.notes ?? '',
  } : { name: '', code: '', parent_id: defaultParentId ?? '', sort_order: '0', is_active: true, notes: '' });
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const excluded = editing ? selfAndDescendants(all, editing.location_id) : new Set<string>();
  const parents = all.filter((l) => !excluded.has(l.location_id));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!draft.name.trim()) {
      setError('Enter a name.');
      return;
    }
    const order = Number.parseInt(draft.sort_order || '0', 10);
    if (Number.isNaN(order) || order < 0) {
      setError('Order must be a whole number, 0 or more.');
      return;
    }
    const input: ShelvingLocationInput = {
      name: draft.name.trim(), code: orNull(draft.code), parent_id: draft.parent_id || null,
      sort_order: order, is_active: draft.is_active, notes: orNull(draft.notes),
    };
    setSaving(true);
    try {
      const saved = editing
        ? await updateShelvingLocation(orgId, editing.location_id, input)
        : await createShelvingLocation(orgId, input);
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
      await deleteShelvingLocation(orgId, editing.location_id);
      onDeleted(editing);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} className="space-y-4" aria-label={editing ? `Edit ${editing.path}` : 'New shelving location'}>
      {error && (
        <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}
      <div>
        <label htmlFor={`${id}-name`} className="block text-sm font-medium text-ink mb-1">Name</label>
        <input id={`${id}-name`} value={draft.name} onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))} className={fieldClass} />
      </div>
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
          <p id={`${id}-code-hint`} className="text-xs text-archive mt-1">Short form for labels, unique in the library.</p>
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
          <p id={`${id}-order-hint`} className="text-xs text-archive mt-1">Among locations in the same place; lower comes first.</p>
        </div>
      </div>
      <div>
        <label htmlFor={`${id}-parent`} className="block text-sm font-medium text-ink mb-1">Inside</label>
        <select id={`${id}-parent`} value={draft.parent_id} onChange={(e) => setDraft((d) => ({ ...d, parent_id: e.target.value }))} className={fieldClass}>
          <option value="">Nothing (a top-level location)</option>
          {parents.map((l) => <option key={l.location_id} value={l.location_id}>{l.path}</option>)}
        </select>
      </div>
      <div className="flex items-center gap-2">
        <input
          id={`${id}-active`}
          type="checkbox"
          checked={draft.is_active}
          onChange={(e) => setDraft((d) => ({ ...d, is_active: e.target.checked }))}
          className="h-5 w-5"
        />
        <label htmlFor={`${id}-active`} className="text-sm text-ink">In use (offered when shelving a holding or a copy)</label>
      </div>
      <div>
        <label htmlFor={`${id}-notes`} className="block text-sm font-medium text-ink mb-1">Notes</label>
        <textarea id={`${id}-notes`} rows={3} value={draft.notes} onChange={(e) => setDraft((d) => ({ ...d, notes: e.target.value }))} className={fieldClass} />
      </div>
      <div className="flex flex-wrap gap-3 pt-2">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Saving…' : editing ? 'Save location' : 'Add location'}
        </button>
        {editing && canDelete && (
          <button type="button" onClick={() => setConfirmDelete(true)} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>
            Delete location
          </button>
        )}
      </div>
      {editing && (
        <ConfirmDialog
          isOpen={confirmDelete}
          onClose={() => setConfirmDelete(false)}
          onConfirm={() => void remove()}
          title={`Delete ${editing.name}?`}
          message={editing.holding_count || editing.item_count || editing.child_count
            ? 'Holdings or copies are here or it has locations inside it, so it cannot be deleted. Move them first, or mark it not in use.'
            : 'The location will be deleted.'}
          confirmText="Delete location"
          confirmStyle="danger"
        />
      )}
    </form>
  );
}

export default function LibraryLocationsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const [includeInactive, setIncludeInactive] = useState(false);
  const [panel, setPanel] = useState<{ mode: 'new'; parentId?: string } | { mode: 'edit'; loc: ShelvingLocation } | null>(null);
  const [announcement, setAnnouncement] = useState('');
  const headingRef = useRef<HTMLHeadingElement>(null);
  const canCreate = hasPermission('library.create');
  const canEdit = hasPermission('library.edit');
  const canDelete = hasPermission('library.delete');

  const { data, isLoading, error } = useQuery({
    queryKey: ['library-locations', orgId, includeInactive ? 'all' : 'active'],
    queryFn: () => getShelvingLocations(orgId!, { include_inactive: includeInactive }),
    enabled: !!orgId,
  });
  // Parents are chosen from every location, in use or not.
  const { data: everything } = useQuery({
    queryKey: ['library-locations', orgId, 'all'],
    queryFn: () => getShelvingLocations(orgId!, { include_inactive: true }),
    enabled: !!orgId && !!panel,
  });

  const locations = data?.items ?? [];
  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['library-locations', orgId] });

  const done = (message: string) => {
    void invalidate();
    setAnnouncement(message);
    setPanel(null);
  };

  return (
    <div className="max-w-5xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-3">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true">
              <MapPin size={28} className="text-bark" />
            </div>
            <div>
              <h1 ref={headingRef} tabIndex={-1} className="text-2xl font-semibold text-ink focus:outline-none">Shelving locations</h1>
              <p className="text-sm text-archive mt-0.5">{data ? plural(data.total, 'location', 'locations') : 'Loading…'}</p>
            </div>
          </div>
          {canCreate && (
            <button type="button" onClick={() => setPanel({ mode: 'new' })} className={`btn btn-secondary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
              <Plus size={18} aria-hidden="true" />
              New location
            </button>
          )}
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Where the library shelves its holdings: branches, rooms and ranges, each inside another.
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>

      <div className="flex items-center gap-2 mb-4">
        <input id={`${uid}-inactive`} type="checkbox" checked={includeInactive} onChange={(e) => setIncludeInactive(e.target.checked)} className="h-5 w-5" />
        <label htmlFor={`${uid}-inactive`} className="text-sm text-ink">Show locations no longer in use</label>
      </div>

      {isLoading && !data ? (
        <div className="flex items-center justify-center min-h-[20vh]"><MadronaLoader label="Loading shelving locations…" /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load shelving locations: {(error as Error).message}
        </p>
      ) : locations.length === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
          <h2 className="text-lg font-medium text-forest">No shelving locations yet</h2>
        </div>
      ) : (
        <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
          <table className="w-full">
            <caption className="sr-only">Shelving locations, each under the location it is in</caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Location</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Code</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Holdings</th>
                {canCreate && <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Actions</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {locations.map((loc) => (
                <tr key={loc.location_id} className="align-top">
                  <th scope="row" className="px-4 py-3 text-left font-normal">
                    <div style={{ paddingLeft: `${loc.depth * 1.5}rem` }}>
                      <button
                        type="button"
                        onClick={() => setPanel({ mode: 'edit', loc })}
                        aria-label={`${loc.path}${loc.is_active ? '' : ', not in use'}`}
                        className={`text-left text-bark hover:text-copper-dark font-medium rounded ${focusRing}`}
                      >
                        {loc.name}
                      </button>
                      {!loc.is_active && <span className="ml-2 text-sm text-archive">Not in use</span>}
                    </div>
                  </th>
                  <td className="px-4 py-3 text-ink">{loc.code || <span className="text-archive">None</span>}</td>
                  <td className="px-4 py-3 text-ink">{formatNumber(loc.holding_count)}</td>
                  {canCreate && (
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => setPanel({ mode: 'new', parentId: loc.location_id })}
                        aria-label={`Add a location inside ${loc.path}`}
                        className={`btn btn-tertiary min-h-[44px] ${focusRing}`}
                      >
                        Add inside
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <SlideOver
        isOpen={!!panel}
        onClose={() => setPanel(null)}
        title={panel?.mode === 'edit' ? panel.loc.path : 'New shelving location'}
        width="lg"
      >
        {panel && (panel.mode === 'new' || canEdit) && (
          <LocationForm
            key={panel.mode === 'edit' ? panel.loc.location_id : `new-${panel.parentId ?? ''}`}
            orgId={orgId!}
            editing={panel.mode === 'edit' ? panel.loc : null}
            all={everything?.items ?? locations}
            defaultParentId={panel.mode === 'new' ? panel.parentId : undefined}
            canDelete={canDelete}
            onSaved={(saved, created) => done(created ? `Added ${saved.path}.` : `Saved ${saved.path}.`)}
            onDeleted={(deleted) => done(`Deleted ${deleted.path}.`)}
          />
        )}
        {panel?.mode === 'edit' && !canEdit && (
          <dl className="space-y-3 text-sm">
            <div><dt className="font-medium text-ink">Code</dt><dd>{panel.loc.code || 'None'}</dd></div>
            <div><dt className="font-medium text-ink">Holdings</dt><dd>{formatNumber(panel.loc.holding_count)}</dd></div>
            {panel.loc.item_count > 0 && (
              <div>
                <dt className="font-medium text-ink">Copies shelved apart from their holding, or here for now</dt>
                <dd>{formatNumber(panel.loc.item_count)}</dd>
              </div>
            )}
            {panel.loc.notes && <div><dt className="font-medium text-ink">Notes</dt><dd>{panel.loc.notes}</dd></div>}
          </dl>
        )}
      </SlideOver>
    </div>
  );
}
