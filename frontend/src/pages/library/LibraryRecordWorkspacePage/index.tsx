/**
 * LibraryRecordWorkspacePage — a library record as a workspace, like the
 * Collections ones: its description in sections, saved as it is edited; the
 * names and subjects on it; the library's copies (holdings and items, holds,
 * notes about the copies, covers and pages); and its change history.
 *
 * Routes: /organizations/:orgId/library/new and /organizations/:orgId/library/:recordId
 *
 * Changing the description takes library.edit (creating one library.create);
 * without it the record reads as text. Holds follow the circulation
 * permissions, as at the holds desk.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { BookOpen, Bookmark, FileText, Globe, History, Image, Library, ScrollText, StickyNote, Tags, Users } from 'lucide-react';
import {
  EditableCheckbox,
  EditableField,
  EditableSelect,
  ReadOnlyBanner,
  RecordAuditHistory,
  SectionGroupDivider,
  WorkspaceErrorBoundary,
  WorkspaceHeader,
  WorkspaceSection,
} from '../../../components/workspace';
import { RecordDetailPageWrapper, SectionOrderProvider } from '../../../components/record-detail';
import ConfirmDialog from '../../../components/ConfirmDialog';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { LibraryAuthorityLinks } from '../../../components/library/LibraryAuthorityLinks';
import { LibraryCopyNotes } from '../../../components/library/LibraryCopyNotes';
import { LibraryHoldings } from '../../../components/library/LibraryHoldings';
import { LibraryMedia } from '../../../components/library/LibraryMedia';
import RecordHolds from '../../../components/library/RecordHolds';
import BriefRecordNotice from '../../../components/library/BriefRecordNotice';
import { useWorkspacePage } from '../../../hooks/useWorkspacePage';
import { usePermissions } from '../../../hooks/usePermissions';
import { cn } from '../../../lib/utils';
import { deleteBibRecord, getBibRecord, RECORD_TYPES, recordTypeLabel, type RecordType } from '../../../lib/api/library';
import { useHasContent, useRecordForm, useRecordSections, useSectionSummaries } from './hooks';
import { ALL_SECTION_IDS, SECTION_GROUP_DEFS, type CheckedKey, type FormData, type TextKey } from './types';

export default function LibraryRecordWorkspacePage() {
  return (
    <SectionOrderProvider>
      <LibraryRecordWorkspace />
    </SectionOrderProvider>
  );
}

function LibraryRecordWorkspace() {
  const { orgId, recordId } = useParams<{ orgId: string; recordId?: string }>();
  const isCreate = !recordId;
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const liveRef = useRef<HTMLParagraphElement>(null);
  const [deleteError, setDeleteError] = useState('');
  const listPath = `/organizations/${orgId}/library`;

  const { data: record, isLoading, error } = useQuery({
    queryKey: ['library-record', orgId, recordId],
    queryFn: () => getBibRecord(orgId!, recordId!),
    enabled: !!orgId && !!recordId,
  });

  const wp = useWorkspacePage({
    entityType: 'bib_record',
    entityId: recordId,
    entityLabel: record?.title ?? undefined,
    orgId,
    canEdit: isCreate ? hasPermission('library.create') : hasPermission('library.edit'),
  });
  const { isEditing, setIsEditing, useNewLayout, canEdit, dialogs } = wp;

  const form = useRecordForm({ orgId, recordId, record });
  const { formData, updateField, save, create, errors, hidden, saveStatus, lastSaved, errorMessage, hasUnsavedChanges } = form;
  const sections = useRecordSections({ orgId, recordId, isEditing, setIsEditing, canEdit, hasUnsavedChanges, save });
  const { expandedSections, getSectionOrder, toggleSection, handleToggleMode, handleEnterEditMode } = sections;
  const summaries = useSectionSummaries(formData, record);
  const hasContent = useHasContent(formData, record);

  const arrival = (location.state as { announce?: string } | null)?.announce ?? '';
  useEffect(() => {
    if (record && arrival) liveRef.current?.focus();
  }, [record, arrival]);

  // After a refused create, the first field to correct.
  const { firstError, refusals } = form;
  useEffect(() => {
    if (!firstError || !refusals) return;
    document.querySelector<HTMLElement>(
      `[data-field="${firstError}"] input, [data-field="${firstError}"] textarea, [data-field="${firstError}"] select`,
    )?.focus();
  }, [firstError, refusals]);

  if (!orgId) return null;
  if (!isCreate && isLoading) {
    return (
      <div className="flex items-center justify-center min-h-[40vh]">
        <MadronaLoader label="Loading library record…" />
      </div>
    );
  }
  if (!isCreate && (error || !record)) {
    return (
      <div className="p-6 max-w-4xl mx-auto text-center py-12">
        <Library size={48} className="mx-auto text-archive mb-4" aria-hidden="true" />
        <h1 className="text-lg font-serif font-medium text-forest mb-2">Library record not found</h1>
        <p role="alert" className="text-accessible-gray">
          {error ? `Could not load this library record: ${(error as Error).message}` : 'The record could not be loaded.'}
        </p>
      </div>
    );
  }

  const canEditCopies = !isCreate && hasPermission('library.edit') && isEditing;
  const title = isCreate ? 'New library record' : (formData.title || record?.title || 'Untitled');
  const typeLabel = recordTypeLabel(formData.record_type);

  /** A field of the description: text in view mode, an input while editing, a lock when hidden. */
  const field = (name: TextKey | 'date_earliest' | 'date_latest', label: string, opts: {
    required?: boolean; helpText?: string; multiline?: boolean; placeholder?: string; className?: string;
  } = {}) => {
    const fieldError = errors[name as CheckedKey];
    return (
      <div data-field={name} className={opts.className}>
        <EditableField
          label={label}
          name={name}
          value={formData[name]}
          isEditing={isEditing}
          onChange={(v) => updateField(name, v as FormData[typeof name])}
          onSave={() => void save()}
          saveStatus={fieldError ? 'error' : undefined}
          saveError={fieldError}
          required={opts.required}
          helpText={opts.helpText}
          multiline={opts.multiline}
          rows={opts.multiline ? 3 : undefined}
          placeholder={opts.placeholder}
          restricted={hidden.has(name)}
        />
      </div>
    );
  };

  const section = (id: string, label: string, icon: ReactNode, children: ReactNode, extra: { badge?: string } = {}) => (
    <WorkspaceSection
      id={id}
      title={label}
      icon={icon}
      badge={extra.badge}
      isExpanded={!!expandedSections[id]}
      onToggle={() => toggleSection(id)}
      isEditing={isEditing}
      order={getSectionOrder(id)}
      isEmpty={!hasContent[id]}
      summary={summaries[id]}
      hint={summaries[id]}
    >
      {children}
    </WorkspaceSection>
  );

  const content = (
    <div className={cn(!useNewLayout && 'p-6 max-w-4xl mx-auto')}>
      {!useNewLayout && (
        <WorkspaceHeader
          backUrl={listPath}
          backText="All records"
          icon={<BookOpen size={24} className="text-archive" aria-hidden="true" />}
          title={title}
          objectNumber={isCreate ? '' : typeLabel}
          isEditing={isEditing}
          saveStatus={saveStatus}
          lastSaved={lastSaved}
          hasUnsavedChanges={hasUnsavedChanges}
          showCreateButton={isCreate}
          createButtonText="Create record"
          onSave={isCreate ? () => void create() : undefined}
          onToggleMode={isCreate ? undefined : handleToggleMode}
        />
      )}

      <p ref={liveRef} tabIndex={-1} role="status" aria-live="polite" className="sr-only">{arrival}</p>
      {errorMessage && (
        <div role="alert" className="mb-4 p-4 bg-semantic-error/10 border border-semantic-error/30 rounded-lg">
          <p className="text-semantic-error">{errorMessage}</p>
          {Object.keys(errors).length > 0 && (
            <ul className="list-disc pl-5 mt-1 text-sm text-semantic-error">
              {(Object.entries(errors) as [CheckedKey, string][]).map(([k, msg]) => <li key={k}>{msg}</li>)}
            </ul>
          )}
        </div>
      )}
      {deleteError && (
        <p role="alert" className="mb-4 p-4 bg-semantic-error/10 border border-semantic-error/30 rounded-lg text-semantic-error">{deleteError}</p>
      )}
      <ReadOnlyBanner visible={!isCreate && !canEdit} />
      {!isCreate && record?.needs_cataloging && (
        <BriefRecordNotice
          orgId={orgId}
          recordId={record.bib_record_id}
          canEdit={canEdit}
          onShow={() => updateField('suppressed', false)}
          onCatalogued={() => {
            queryClient.setQueryData(['library-record', orgId, recordId], (old: typeof record) => (old ? { ...old, needs_cataloging: false } : old));
            void queryClient.invalidateQueries({ queryKey: ['library-to-catalog', orgId] });
          }}
        />
      )}

      <div className="flex flex-col gap-4">
        {!isCreate && record && (
          <>
            {useNewLayout && <SectionGroupDivider label="Copies" icon={Library} />}
            {section('holdings', 'Holdings and copies', <Library size={18} />, (
              <LibraryHoldings orgId={orgId} recordId={record.bib_record_id} holdings={record.holdings ?? []} canEdit={canEditCopies} />
            ))}
            {hasPermission('library.circulation.view') && section('holds', 'Holds', <Bookmark size={18} />, (
              <RecordHolds orgId={orgId} recordId={record.bib_record_id} title={record.title ?? ''} names={record.names} holdings={record.holdings ?? []} />
            ))}
            {section('copy_notes', 'About the library’s copies', <ScrollText size={18} />, (
              <LibraryCopyNotes
                orgId={orgId}
                recordId={record.bib_record_id}
                notes={record.copy_notes ?? []}
                holdings={record.holdings ?? []}
                canEdit={canEditCopies}
              />
            ))}
            {section('media', 'Covers and pages', <Image size={18} />, (
              <LibraryMedia orgId={orgId} target={{ kind: 'record', recordId: record.bib_record_id }} canEdit={canEditCopies} title="Covers and pages" isbn={record.isbn} />
            ))}
          </>
        )}

        {useNewLayout && <SectionGroupDivider label="Description" icon={BookOpen} />}
        {section('title', 'Title and responsibility', <BookOpen size={18} />, (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div data-field="record_type">
              <EditableSelect
                label="Record type"
                name="record_type"
                value={formData.record_type}
                isEditing={isEditing}
                onChange={(v) => updateField('record_type', v as RecordType)}
                onSave={() => void save()}
                options={RECORD_TYPES.map((t) => ({ value: t.value, label: t.label }))}
                placeholder="Choose a type"
                saveStatus={errors.record_type ? 'error' : undefined}
                saveError={errors.record_type}
                required
                restricted={hidden.has('record_type')}
              />
            </div>
            {field('title', 'Title', { required: true, className: 'md:col-span-2' })}
            {field('subtitle', 'Subtitle', { className: 'md:col-span-3' })}
            {field('statement_of_responsibility', 'Statement of responsibility', {
              helpText: 'As printed on it, for example “by Eleanor Whitfield; narrated by …”.', className: 'md:col-span-2',
            })}
            {field('edition', 'Edition')}
          </div>
        ))}
        {section('publication', 'Publication', <Globe size={18} />, (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {field('place', 'Place of publication')}
            {field('publisher', 'Publisher', { className: 'md:col-span-2' })}
            {field('date_display', 'Date', { helpText: 'As it should be shown, for example “c1957” or “1956–1968”.' })}
            {field('date_earliest', 'Earliest year', { helpText: 'For sorting and searching.' })}
            {field('date_latest', 'Latest year', { helpText: 'Same as earliest for a single year.' })}
          </div>
        ))}
        {section('physical', 'Description', <FileText size={18} />, (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {field('extent', 'Extent', { helpText: 'For example “3 volumes of braille” or “6 audio cassettes”.' })}
            {field('language', 'Language')}
            {field('series_statement', 'Series', { className: 'md:col-span-2' })}
            {field('format_notes', 'Format notes', {
              multiline: true, helpText: 'Braille grade, print size, playback format and similar.', className: 'md:col-span-2',
            })}
          </div>
        ))}
        {section('identifiers', 'Identifiers and classification', <Tags size={18} />, (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {field('isbn', 'ISBN')}
            {field('issn', 'ISSN')}
            {field('lccn', 'LC control number (LCCN)')}
            {field('oclc_number', 'OCLC number')}
            {field('call_number', 'Call number', { helpText: 'Classification, for example TT848 .W55 1990.', className: 'md:col-span-2' })}
          </div>
        ))}
        {!hidden.has('notes') && section('notes', 'Notes', <StickyNote size={18} />, field('notes', 'Notes', { multiline: true }))}
        {!hidden.has('suppressed') && section('catalog', 'Public catalog', <Globe size={18} />, (
          <EditableCheckbox
            label="Hide this record from the public catalog"
            value={formData.suppressed}
            isEditing={isEditing}
            onChange={(v) => updateField('suppressed', v)}
            onSave={() => void save()}
            description="The public catalog shows every record that is not hidden. Hide records that are on order, being processed or for staff only."
            restricted={hidden.has('suppressed')}
          />
        ))}

        {!isCreate && record && (
          <>
            {useNewLayout && <SectionGroupDivider label="Headings" icon={Tags} />}
            {section('names', 'Names', <Users size={18} />, (
              <LibraryAuthorityLinks
                orgId={orgId}
                recordId={record.bib_record_id}
                names={record.names ?? []}
                subjects={record.subjects ?? []}
                show="names"
                canEdit={canEditCopies}
                canCreate={hasPermission('library.create')}
              />
            ))}
            {section('subjects', 'Subjects', <Tags size={18} />, (
              <LibraryAuthorityLinks
                orgId={orgId}
                recordId={record.bib_record_id}
                names={record.names ?? []}
                subjects={record.subjects ?? []}
                show="subjects"
                canEdit={canEditCopies}
                canCreate={hasPermission('library.create')}
              />
            ))}

            {useNewLayout && <SectionGroupDivider label="Admin" icon={History} />}
            {section('history', 'Change history', <History size={18} />, (
              <RecordAuditHistory organizationId={orgId} entityType="bib_record" entityId={record.bib_record_id} title="Change history" />
            ))}
          </>
        )}
      </div>

      <ConfirmDialog
        isOpen={dialogs.showDeleteConfirm}
        onClose={() => dialogs.setShowDeleteConfirm(false)}
        onConfirm={async () => {
          dialogs.setShowDeleteConfirm(false);
          try {
            await deleteBibRecord(orgId, recordId!);
            void queryClient.invalidateQueries({ queryKey: ['library-records', orgId] });
            navigate(listPath, { state: { announce: 'Library record deleted.' } });
          } catch (err) {
            setDeleteError(`Could not delete: ${(err as Error).message}`);
          }
        }}
        title="Delete this library record?"
        message="The record, its holdings and copies, and its name, subject and media links will be deleted. The name and subject headings and the media files themselves are not changed."
        confirmText="Delete record"
        confirmStyle="danger"
      />
    </div>
  );

  if (useNewLayout && record) {
    return (
      <WorkspaceErrorBoundary backUrl={listPath} backLabel="Back to the library">
        <RecordDetailPageWrapper
          object={null}
          media={[]}
          sectionIds={ALL_SECTION_IDS.filter((id) => !(
            (id === 'holds' && !hasPermission('library.circulation.view'))
            || (id === 'notes' && hidden.has('notes'))
            || (id === 'catalog' && hidden.has('suppressed'))
          ))}
          sectionGroups={SECTION_GROUP_DEFS}
          sectionData={{
            title: { title: formData.title, record_type: formData.record_type },
            publication: { publisher: formData.publisher, date_display: formData.date_display },
            physical: { extent: formData.extent },
            identifiers: { isbn: formData.isbn, call_number: formData.call_number },
            notes: { notes: formData.notes },
            catalog: { exists: true },
            names: { count: record.names?.length || null },
            subjects: { count: record.subjects?.length || null },
            holdings: { count: record.holdings?.length || null },
            holds: { exists: true },
            copy_notes: { count: record.copy_notes?.length || null },
            media: { exists: true },
            history: { exists: true },
          }}
          permissions={{ canCreateTask: false, canViewHistory: true, canDelete: hasPermission('library.delete') }}
          callbacks={{ onDelete: () => dialogs.setShowDeleteConfirm(true) }}
          isEditing={isEditing}
          onSectionNavigate={handleEnterEditMode}
          pageType="library_record"
          enabled
          showHeader
          showRail={false}
          title={title}
          objectNumber={typeLabel}
          subtitle={record.statement_of_responsibility ?? undefined}
          backUrl={listPath}
          backLabel="Back to the library"
        >
          {content}
        </RecordDetailPageWrapper>
      </WorkspaceErrorBoundary>
    );
  }

  return (
    <WorkspaceErrorBoundary backUrl={listPath} backLabel="Back to the library">
      {content}
    </WorkspaceErrorBoundary>
  );
}
