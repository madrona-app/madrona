/**
 * LibraryTypesPage — the library's material types and loan types.
 *
 * Route: /organizations/:orgId/library/types
 *
 * Two lists the library keeps for itself: what a copy is (book, braille
 * volume, audio CD) and how it lends (standard loan, short loan, reading
 * room only). Copies take one of each, and a loan type for now, in the item
 * editor. A type copies have cannot be deleted; it can be marked not in use,
 * which stops it being offered.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, Shapes } from 'lucide-react';
import {
  createLibraryType,
  deleteLibraryType,
  getLibraryTypes,
  updateLibraryType,
  type LibraryType,
  type LibraryTypeInput,
  type LibraryTypeKind,
} from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { SlideOver } from '../../components/ui/SlideOver';
import ConfirmDialog from '../../components/ConfirmDialog';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

const orNull = (s: string) => (s.trim() ? s.trim() : null);
const copies = (n: number) => `${formatNumber(n)} ${n === 1 ? 'copy' : 'copies'}`;

interface KindText {
  kind: LibraryTypeKind;
  /** "material type" */
  noun: string;
  heading: string;
  about: string;
  examples: string;
}

const KINDS: KindText[] = [
  {
    kind: 'material-types',
    noun: 'material type',
    heading: 'Material types',
    about: 'What a copy is. An audiobook may be held on CD and on cartridge: each copy says which.',
    examples: 'For example: book, braille volume, audio CD, digital cartridge, map.',
  },
  {
    kind: 'loan-types',
    noun: 'loan type',
    heading: 'Loan types',
    about: 'How a copy lends. A copy can also have a loan type for now, such as a reserve-shelf loan; circulation rules will use both.',
    examples: 'For example: standard loan, short loan, reading room only.',
  },
];

interface Draft {
  name: string;
  code: string;
  description: string;
  sort_order: string;
  is_active: boolean;
}

function TypeForm({
  orgId, text, editing, canDelete, onSaved, onDeleted,
}: {
  orgId: string;
  text: KindText;
  editing: LibraryType | null;
  canDelete: boolean;
  onSaved: (saved: LibraryType, created: boolean) => void;
  onDeleted: (deleted: LibraryType) => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState<Draft>(editing ? {
    name: editing.name, code: editing.code ?? '', description: editing.description ?? '',
    sort_order: String(editing.sort_order), is_active: editing.is_active,
  } : { name: '', code: '', description: '', sort_order: '0', is_active: true });
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const nameRef = useRef<HTMLInputElement>(null);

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
    setSaving(true);
    try {
      const saved = editing
        ? await updateLibraryType(orgId, text.kind, editing.id, input)
        : await createLibraryType(orgId, text.kind, input);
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
      await deleteLibraryType(orgId, text.kind, editing.id);
      onDeleted(editing);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <form noValidate onSubmit={(e) => void submit(e)} className="space-y-4" aria-label={editing ? `Edit ${editing.name}` : `New ${text.noun}`}>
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
        <p id={`${id}-name-hint`} className="text-xs text-archive mt-1">{text.examples} Unique in the library.</p>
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
        <label htmlFor={`${id}-active`} className="text-sm text-ink">In use (offered when describing a copy)</label>
      </div>
      <div className="flex flex-wrap gap-3 pt-2">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Saving…' : editing ? `Save ${text.noun}` : `Add ${text.noun}`}
        </button>
        {editing && canDelete && (
          <button type="button" onClick={() => setConfirmDelete(true)} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>
            Delete {text.noun}
          </button>
        )}
      </div>
      {editing && (
        <ConfirmDialog
          isOpen={confirmDelete}
          onClose={() => setConfirmDelete(false)}
          onConfirm={() => void remove()}
          title={`Delete ${editing.name}?`}
          message={editing.item_count
            ? `${copies(editing.item_count)} ${editing.item_count === 1 ? 'has' : 'have'} it, so it cannot be deleted. Give them another ${text.noun} first, or mark it not in use.`
            : `The ${text.noun} will be deleted.`}
          confirmText={`Delete ${text.noun}`}
          confirmStyle="danger"
        />
      )}
    </form>
  );
}

function TypeSection({
  orgId, text, includeInactive, onOpen,
}: {
  orgId: string;
  text: KindText;
  includeInactive: boolean;
  onOpen: (type: LibraryType | null) => void;
}) {
  const { hasPermission } = usePermissions();
  const id = useId();
  const canCreate = hasPermission('library.create');
  const { data, isLoading, error } = useQuery({
    queryKey: ['library-types', orgId, text.kind, includeInactive ? 'all' : 'active'],
    queryFn: () => getLibraryTypes(orgId, text.kind, { include_inactive: includeInactive }),
  });
  const types = data?.items ?? [];

  return (
    <section aria-labelledby={`${id}-heading`} className="bg-parchment border border-lichen rounded-lg p-6 mb-4">
      <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3 mb-3">
        <div>
          <h2 id={`${id}-heading`} className="text-lg font-semibold text-forest">{text.heading}</h2>
          <p className="text-sm text-archive mt-0.5">{text.about}</p>
        </div>
        {canCreate && (
          <button type="button" onClick={() => onOpen(null)} className={`btn btn-secondary flex items-center gap-2 min-h-[44px] shrink-0 ${focusRing}`}>
            <Plus size={18} aria-hidden="true" />
            New {text.noun}
          </button>
        )}
      </div>
      {isLoading && !data ? (
        <div className="flex items-center justify-center min-h-[10vh]"><MadronaLoader label={`Loading ${text.heading.toLowerCase()}…`} /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load {text.heading.toLowerCase()}: {(error as Error).message}
        </p>
      ) : types.length === 0 ? (
        <p className="text-sm text-archive">No {text.heading.toLowerCase()} yet. {text.examples}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full">
            <caption className="sr-only">{text.heading}</caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Name</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Code</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Copies</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {types.map((t) => (
                <tr key={t.id} className="align-top">
                  <th scope="row" className="px-4 py-3 text-left font-normal">
                    <button
                      type="button"
                      onClick={() => onOpen(t)}
                      aria-label={`${t.name}${t.is_active ? '' : ', not in use'}`}
                      className={`text-left text-bark hover:text-copper-dark font-medium rounded ${focusRing}`}
                    >
                      {t.name}
                    </button>
                    {!t.is_active && <span className="ml-2 text-sm text-archive">Not in use</span>}
                    {t.description && <p className="text-sm text-archive mt-0.5">{t.description}</p>}
                  </th>
                  <td className="px-4 py-3 text-ink">{t.code || <span className="text-archive">None</span>}</td>
                  <td className="px-4 py-3 text-ink">{formatNumber(t.item_count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export default function LibraryTypesPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const [includeInactive, setIncludeInactive] = useState(false);
  const [panel, setPanel] = useState<{ text: KindText; type: LibraryType | null } | null>(null);
  const [announcement, setAnnouncement] = useState('');
  const canEdit = hasPermission('library.edit');
  const canDelete = hasPermission('library.delete');

  const done = (message: string) => {
    void queryClient.invalidateQueries({ queryKey: ['library-types', orgId] });
    setAnnouncement(message);
    setPanel(null);
  };

  if (!orgId) return null;
  return (
    <div className="max-w-5xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex items-center gap-4 min-w-0 mb-3">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true">
            <Shapes size={28} className="text-bark" />
          </div>
          <h1 className="text-2xl font-semibold text-ink">Material and loan types</h1>
        </div>
        <p className="text-sm text-archive leading-relaxed">
          The library&apos;s own lists of what its copies are and how they lend. Each copy takes one of each in the item editor.
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>

      <div className="flex items-center gap-2 mb-4">
        <input id={`${uid}-inactive`} type="checkbox" checked={includeInactive} onChange={(e) => setIncludeInactive(e.target.checked)} className="h-5 w-5" />
        <label htmlFor={`${uid}-inactive`} className="text-sm text-ink">Show types no longer in use</label>
      </div>

      {KINDS.map((text) => (
        <TypeSection
          key={text.kind}
          orgId={orgId}
          text={text}
          includeInactive={includeInactive}
          onOpen={(type) => setPanel({ text, type })}
        />
      ))}

      <SlideOver
        isOpen={!!panel}
        onClose={() => setPanel(null)}
        title={panel?.type ? panel.type.name : `New ${panel?.text.noun ?? 'type'}`}
        width="lg"
      >
        {panel && (!panel.type || canEdit) && (
          <TypeForm
            key={panel.type ? panel.type.id : `new-${panel.text.kind}`}
            orgId={orgId}
            text={panel.text}
            editing={panel.type}
            canDelete={canDelete}
            onSaved={(saved, created) => done(created ? `Added ${saved.name}.` : `Saved ${saved.name}.`)}
            onDeleted={(deleted) => done(`Deleted ${deleted.name}.`)}
          />
        )}
        {panel?.type && !canEdit && (
          <dl className="space-y-3 text-sm">
            <div><dt className="font-medium text-ink">Code</dt><dd>{panel.type.code || 'None'}</dd></div>
            <div><dt className="font-medium text-ink">Copies</dt><dd>{formatNumber(panel.type.item_count)}</dd></div>
            <div><dt className="font-medium text-ink">In use</dt><dd>{panel.type.is_active ? 'Yes' : 'No'}</dd></div>
            {panel.type.description && <div><dt className="font-medium text-ink">Description</dt><dd>{panel.type.description}</dd></div>}
          </dl>
        )}
      </SlideOver>
    </div>
  );
}
