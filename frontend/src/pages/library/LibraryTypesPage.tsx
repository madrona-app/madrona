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
import { useId, useState } from 'react';
import { useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { Shapes } from 'lucide-react';
import type { LibraryType } from '../../lib/api/library';
import { usePermissions } from '../../hooks/usePermissions';
import { SlideOver } from '../../components/ui/SlideOver';
import { ListEntryDetails, ListEntryForm, ListSection } from '../../components/library/LibraryLists';
import { LOAN_TYPES, MATERIAL_TYPES, type ListKind } from '../../components/library/libraryListKinds';

const KINDS: ListKind[] = [MATERIAL_TYPES, LOAN_TYPES];

export default function LibraryTypesPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const [includeInactive, setIncludeInactive] = useState(false);
  const [panel, setPanel] = useState<{ list: ListKind; type: LibraryType | null } | null>(null);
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

      {KINDS.map((list) => (
        <ListSection
          key={list.kind}
          orgId={orgId}
          list={list}
          includeInactive={includeInactive}
          onOpen={(type) => setPanel({ list, type })}
        />
      ))}

      <SlideOver
        isOpen={!!panel}
        onClose={() => setPanel(null)}
        title={panel?.type ? panel.type.name : `New ${panel?.list.noun ?? 'type'}`}
        width="lg"
      >
        {panel && (!panel.type || canEdit) && (
          <ListEntryForm
            key={panel.type ? panel.type.id : `new-${panel.list.kind}`}
            orgId={orgId}
            list={panel.list}
            editing={panel.type}
            canDelete={canDelete}
            onSaved={(saved, created) => done(created ? `Added ${saved.name}.` : `Saved ${saved.name}.`)}
            onDeleted={(deleted) => done(`Deleted ${deleted.name}.`)}
          />
        )}
        {panel?.type && !canEdit && <ListEntryDetails list={panel.list} entry={panel.type} />}
      </SlideOver>
    </div>
  );
}
