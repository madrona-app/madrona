/**
 * LibraryPatronCategoriesPage — the library's own kinds of patron.
 *
 * Route: /organizations/:orgId/library/patrons/categories
 *
 * A visiting researcher, staff, a student, a reader by post: each category
 * says how long a registration in it lasts, and circulation rules match on
 * it. Kept by whoever registers patrons (library.patrons.edit); a category
 * patrons have cannot be deleted, but it can be marked not in use.
 */
import { useId, useState } from 'react';
import { useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { IdCard } from 'lucide-react';
import { PageHeader } from '../../components/ui/PageHeader';
import type { LibraryType } from '../../lib/api/library';
import { usePermissions } from '../../hooks/usePermissions';
import { SlideOver } from '../../components/ui/SlideOver';
import { ListEntryDetails, ListEntryForm, ListSection } from '../../components/library/LibraryLists';
import { PATRON_CATEGORIES } from '../../components/library/libraryListKinds';


export default function LibraryPatronCategoriesPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const [includeInactive, setIncludeInactive] = useState(false);
  const [panel, setPanel] = useState<{ category: LibraryType | null } | null>(null);
  const [announcement, setAnnouncement] = useState('');
  const canEdit = hasPermission(PATRON_CATEGORIES.permissions.edit);
  const canDelete = hasPermission(PATRON_CATEGORIES.permissions.delete);

  const done = (message: string) => {
    void queryClient.invalidateQueries({ queryKey: ['library-types', orgId, 'patron-categories'] });
    setAnnouncement(message);
    setPanel(null);
  };

  if (!orgId) return null;
  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader
        icon={IdCard}
        title="Patron categories"
        intro="Your library’s kinds of patron. Rules and fees can depend on them."
        back={{ to: `/organizations/${orgId}/library/patrons`, label: 'All patrons' }}
      />

      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>

      <div className="flex items-center gap-2 mb-4">
        <input id={`${uid}-inactive`} type="checkbox" checked={includeInactive} onChange={(e) => setIncludeInactive(e.target.checked)} className="h-5 w-5" />
        <label htmlFor={`${uid}-inactive`} className="text-sm text-ink">Show categories no longer in use</label>
      </div>

      <ListSection
        orgId={orgId}
        list={PATRON_CATEGORIES}
        includeInactive={includeInactive}
        onOpen={(category) => setPanel({ category })}
      />

      <SlideOver
        isOpen={!!panel}
        onClose={() => setPanel(null)}
        title={panel?.category ? panel.category.name : 'New patron category'}
        width="lg"
      >
        {panel && (!panel.category || canEdit) && (
          <ListEntryForm
            key={panel.category ? panel.category.id : 'new'}
            orgId={orgId}
            list={PATRON_CATEGORIES}
            editing={panel.category}
            canDelete={canDelete}
            onSaved={(saved, created) => done(created ? `Added ${saved.name}.` : `Saved ${saved.name}.`)}
            onDeleted={(deleted) => done(`Deleted ${deleted.name}.`)}
          />
        )}
        {panel?.category && !canEdit && <ListEntryDetails list={PATRON_CATEGORIES} entry={panel.category} />}
      </SlideOver>
    </div>
  );
}
