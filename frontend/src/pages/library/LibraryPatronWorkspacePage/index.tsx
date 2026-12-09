/**
 * LibraryPatronWorkspacePage — a patron as a workspace, like the library
 * record and the Collections ones: how they stand with the library, their
 * loans, holds, fines and reading-room requests; then who they are, how to
 * reach them, their research and their registration, saved as they are
 * edited; and their change history.
 *
 * Routes: /organizations/:orgId/library/patrons/new
 *         /organizations/:orgId/library/patrons/:patronId
 *
 * Seeing a patron takes library.patrons.view, registering or changing one
 * library.patrons.edit, deleting one library.patrons.delete; without edit the
 * patron reads as text. Loans, holds, requests, fines and notices follow the
 * circulation permissions. A new registration in a category with a registration period
 * ends that many months after it starts (filled in until set by hand);
 * renewing adds the period again.
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeftRight, Ban, BookOpenCheck, Bookmark, Coins, Contact, Eye, GraduationCap, History, IdCard, KeyRound, Mail, RefreshCw, Share2, StickyNote, UserRound } from 'lucide-react';
import {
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
import PatronStanding from '../../../components/library/desk/PatronStanding';
import { useDeskPatron } from '../../../components/library/desk/useDeskPatron';
import { button } from '../../../components/library/libraryStyles';
import PatronBlocks from '../../../components/library/PatronBlocks';
import PatronHolds from '../../../components/library/PatronHolds';
import PatronNotices from '../../../components/library/PatronNotices';
import PatronPin from '../../../components/library/PatronPin';
import PatronCharges from '../../../components/library/PatronCharges';
import PatronLoans from '../../../components/library/PatronLoans';
import PatronRequests from '../../../components/library/PatronRequests';
import PatronSharing from '../../../components/library/PatronSharing';
import PatronReads from '../../../components/library/PatronReads';
import { formatPeriod } from '../../../components/library/libraryListKinds';
import { useWorkspacePage } from '../../../hooks/useWorkspacePage';
import { usePermissions } from '../../../hooks/usePermissions';
import { formatDayShort } from '@/lib/formatters';
import { cn } from '../../../lib/utils';
import { deleteLibraryPatron, getLibraryPatron, getLibraryTypes, libraryDeskPatronKey, renewLibraryPatron } from '../../../lib/api/library';
import { circulationSummaries, usePatronForm, usePatronSections, useSectionSummaries } from './hooks';
import { ALL_SECTION_IDS, SECTION_GROUP_DEFS, type CheckedKey, type Field } from './types';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

export default function LibraryPatronWorkspacePage() {
  return (
    <SectionOrderProvider>
      <LibraryPatronWorkspace />
    </SectionOrderProvider>
  );
}

function LibraryPatronWorkspace() {
  const { orgId, patronId } = useParams<{ orgId: string; patronId?: string }>();
  const isCreate = !patronId;
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const [announcement, setAnnouncement] = useState('');
  const [failure, setFailure] = useState('');
  const list = `/organizations/${orgId}/library/patrons`;

  const { data: patron, isLoading, error } = useQuery({
    queryKey: ['library-patron', orgId, patronId],
    queryFn: () => getLibraryPatron(orgId!, patronId!),
    enabled: !!orgId && !isCreate,
  });
  const { data: categories } = useQuery({
    queryKey: ['library-types', orgId, 'patron-categories', 'all'],
    queryFn: () => getLibraryTypes(orgId!, 'patron-categories', { include_inactive: true }),
    enabled: !!orgId,
  });
  const categoryOf = useCallback(
    (id: string) => (categories?.items ?? []).find((c) => c.id === id), [categories],
  );

  const wp = useWorkspacePage({
    entityType: 'library_patron',
    entityId: patronId,
    entityLabel: patron?.display_name,
    orgId,
    canEdit: hasPermission('library.patrons.edit'),
  });
  const { isEditing, setIsEditing, useNewLayout, canEdit, dialogs } = wp;

  const monthsOf = useCallback((id: string) => categoryOf(id)?.registration_months, [categoryOf]);
  const form = usePatronForm({ orgId, patronId, patron, monthsOf });
  const { formData, updateField, save, register, renewed, errors, saveStatus, lastSaved, errorMessage, hasUnsavedChanges } = form;
  const seesCirculation = !isCreate && hasPermission('library.circulation.view');
  const { data: desk } = useDeskPatron(orgId, seesCirculation ? patronId : null);
  const sections = usePatronSections({ orgId, patronId, seesCirculation, isEditing, setIsEditing, canEdit, hasUnsavedChanges, save });
  const { expandedSections, getSectionOrder, toggleSection, handleToggleMode, handleEnterEditMode } = sections;
  const chosen = categoryOf(formData.category_id);
  const formSummaries = useSectionSummaries(formData, chosen?.name ?? patron?.category_name ?? undefined);
  const summaries: Record<string, string | undefined> = {
    ...formSummaries,
    ...(desk && circulationSummaries(desk)),
    blocks: patron?.blocked ? 'Blocked' : undefined,
    pin: patron ? (patron.pin_locked_until ? 'Locked after wrong PINs' : patron.pin_set ? 'Set' : 'None') : undefined,
  };

  // Said after registering, which opens the new patron's page: a moment
  // after it appears, so screen readers notice the change.
  const carried = (location.state as { announcement?: string } | null)?.announcement;
  useEffect(() => {
    if (!carried) return undefined;
    const t = setTimeout(() => setAnnouncement(carried), 50);
    return () => clearTimeout(t);
  }, [carried]);

  const { firstError, refusals } = form;
  useEffect(() => {
    if (!firstError || !refusals) return;
    document.querySelector<HTMLElement>(`[data-field="${firstError}"] input, [data-field="${firstError}"] textarea`)?.focus();
  }, [firstError, refusals]);

  if (!orgId) return null;
  if (!isCreate && isLoading) {
    return <div className="flex items-center justify-center min-h-[40vh]"><MadronaLoader label="Loading patron…" /></div>;
  }
  if (!isCreate && (error || !patron)) {
    return (
      <div className="p-6 max-w-4xl mx-auto text-center py-12">
        <IdCard size={48} className="mx-auto text-archive mb-4" aria-hidden="true" />
        <h1 className="text-lg font-serif font-medium text-forest mb-2">Patron not found</h1>
        <p role="alert" className="text-accessible-gray">Could not load the patron: {(error as Error | null)?.message ?? 'not found'}</p>
      </div>
    );
  }
  if (isCreate && !canEdit) {
    return <p role="alert" className="p-6 text-semantic-error">You may not register patrons.</p>;
  }

  const actsOnCirculation = hasPermission('library.circulation.edit');
  const seesReads = !isCreate && hasPermission('library.manage');
  const title = isCreate ? 'Register patron' : (patron?.display_name || 'Patron');
  const period = patron?.category_registration_months;
  const offered = (categories?.items ?? []).filter((c) => c.is_active || c.id === patron?.category_id);
  const endHint = chosen?.registration_months
    ? `${chosen.name} registrations last ${formatPeriod(chosen.registration_months).toLowerCase()}. Leave empty if it doesn’t end.`
    : 'Leave empty if it doesn’t end.';
  const standing = patron && [
    patron.category_name, patron.card_number && `Card ${patron.card_number}`,
    patron.status === 'expired'
      ? `Registration ended ${formatDayShort(patron.expires_on)}`
      : patron.expires_on ? `Registered until ${formatDayShort(patron.expires_on)}` : 'Registration does not end',
  ].filter(Boolean).join(' · ');

  const field = (name: Field, label: string, opts: {
    required?: boolean; helpText?: string; multiline?: boolean; type?: 'text' | 'date' | 'email'; className?: string;
  } = {}) => {
    const fieldError = errors[name as CheckedKey];
    return (
      <div data-field={name} className={opts.className}>
        <EditableField
          label={label}
          name={name}
          value={formData[name]}
          isEditing={isEditing}
          onChange={(v) => updateField(name, v)}
          onSave={() => void save()}
          saveStatus={fieldError ? 'error' : undefined}
          saveError={fieldError}
          required={opts.required}
          helpText={opts.helpText}
          multiline={opts.multiline}
          rows={opts.multiline ? 3 : undefined}
          type={opts.type}
          emptyText={opts.type === 'date' ? 'Not recorded' : undefined}
        />
      </div>
    );
  };

  const section = (id: string, label: string, icon: ReactNode, children: ReactNode, empty = false) => (
    <WorkspaceSection
      id={id}
      title={label}
      icon={icon}
      isExpanded={!!expandedSections[id]}
      onToggle={() => toggleSection(id)}
      isEditing={isEditing}
      order={getSectionOrder(id)}
      isEmpty={empty}
      summary={summaries[id]}
      hint={summaries[id]}
    >
      {children}
    </WorkspaceSection>
  );

  const renew = async () => {
    if (!patron) return;
    setFailure('');
    try {
      const next = await renewLibraryPatron(orgId, patron.patron_id);
      renewed(next);
      queryClient.setQueryData(['library-patron', orgId, patron.patron_id], next);
      void queryClient.invalidateQueries({ queryKey: ['library-patrons', orgId] });
      void queryClient.invalidateQueries({ queryKey: libraryDeskPatronKey(orgId, patron.patron_id) });
      setAnnouncement(`Renewed until ${formatDayShort(next.expires_on)}.`);
    } catch (err) {
      setFailure((err as Error).message);
    }
  };

  const content = (
    <div className={cn(!useNewLayout && 'p-6 max-w-4xl mx-auto')}>
      {!useNewLayout && (
        <WorkspaceHeader
          backUrl={list}
          backText="All patrons"
          icon={<IdCard size={24} className="text-archive" aria-hidden="true" />}
          title={title}
          objectNumber={patron?.card_number ?? ''}
          isEditing={isEditing}
          saveStatus={saveStatus}
          lastSaved={lastSaved}
          hasUnsavedChanges={hasUnsavedChanges}
          showCreateButton={isCreate}
          createButtonText="Register patron"
          onSave={isCreate ? () => void register() : undefined}
          onToggleMode={isCreate ? undefined : handleToggleMode}
        />
      )}

      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>
      {patron?.blocked && (
        <p className="mb-4 p-4 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-semantic-error font-medium flex items-center gap-2">
          <Ban size={18} aria-hidden="true" />
          Blocked: {patron.display_name} can&apos;t place requests, be handed anything or borrow while the block is in force.
        </p>
      )}
      {(errorMessage || failure) && (
        <div role="alert" className="mb-4 p-4 bg-semantic-error/10 border border-semantic-error/30 rounded-lg">
          <p className="text-semantic-error">{errorMessage || failure}</p>
          {errorMessage && Object.keys(errors).length > 0 && (
            <ul className="list-disc pl-5 mt-1 text-sm text-semantic-error">
              {(Object.entries(errors) as [CheckedKey, string][]).map(([k, msg]) => <li key={k}>{msg}</li>)}
            </ul>
          )}
        </div>
      )}
      <ReadOnlyBanner visible={!isCreate && !canEdit} />

      {patron && desk && (
        <section aria-label="At a glance" className="mb-4 bg-parchment border border-lichen rounded-lg px-6 py-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <PatronStanding patron={desk} blockSaid={patron.blocked} className="grow basis-60" />
            <div className="flex flex-wrap gap-3">
              {patron.status === 'expired' && canEdit && period ? (
                <button type="button" onClick={() => void renew()} className={button.secondary}>Renew registration</button>
              ) : null}
              {actsOnCirculation && (
                <Link to={`/organizations/${orgId}/library/loans?patron=${patron.patron_id}`} className={button.primary}>
                  Check out or renew loans
                </Link>
              )}
            </div>
          </div>
        </section>
      )}

      <div className="flex flex-col gap-4">
        {!isCreate && patron && (
          <>
            {useNewLayout && <SectionGroupDivider label="Circulation" icon={ArrowLeftRight} />}
            {seesCirculation && section('loans', 'On loan', <ArrowLeftRight size={18} />, (
              <PatronLoans orgId={orgId} patronId={patron.patron_id} />
            ))}
            {seesCirculation && section('holds', 'Holds', <Bookmark size={18} />, (
              <PatronHolds orgId={orgId} patronId={patron.patron_id} canPlace={actsOnCirculation} />
            ))}
            {seesCirculation && section('charges', 'Fines and charges', <Coins size={18} />, (
              <PatronCharges
                orgId={orgId}
                patronId={patron.patron_id}
                canEdit={actsOnCirculation}
                canManage={hasPermission('library.circulation.manage')}
              />
            ))}
            {section('blocks', 'Blocks', <Ban size={18} />, (
              <PatronBlocks orgId={orgId} patronId={patron.patron_id} patronName={patron.display_name} canEdit={canEdit} />
            ))}
            {seesCirculation && section('requests', 'Reading-room requests', <BookOpenCheck size={18} />, (
              <PatronRequests orgId={orgId} patronId={patron.patron_id} canPlace={actsOnCirculation} />
            ))}
            {seesCirculation && section('notices', 'Notices', <Mail size={18} />, (
              <PatronNotices orgId={orgId} patronId={patron.patron_id} hasEmail={!!patron.email} />
            ))}
          </>
        )}

        {useNewLayout && <SectionGroupDivider label="Patron" icon={IdCard} />}
        {section('identity', 'Who they are', <UserRound size={18} />, (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {field('family_name', 'Family name', { required: true })}
            {field('given_names', 'Given names')}
            {field('card_number', 'Card number', { helpText: 'The number on their library card, unique in the library.' })}
          </div>
        ))}
        {section('contact', 'How to reach them', <Contact size={18} />, (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {field('email', 'Email', { type: 'email' })}
            {field('phone', 'Phone')}
            {field('address', 'Address', { multiline: true, className: 'md:col-span-2' })}
          </div>
        ), !(formData.email || formData.phone || formData.address) && !isEditing)}
        {section('research', 'Their research', <GraduationCap size={18} />, (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {field('affiliation', 'Affiliation', { helpText: 'A university, society or employer, if they gave one.' })}
            {field('research_topic', 'Research topic', { multiline: true, className: 'md:col-span-2' })}
          </div>
        ), !(formData.affiliation || formData.research_topic) && !isEditing)}
        {section('registration', 'Registration', <IdCard size={18} />, (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <EditableSelect
                label="Category"
                name="category_id"
                value={formData.category_id}
                isEditing={isEditing}
                onChange={(v) => updateField('category_id', v)}
                onSave={() => void save()}
                options={offered.map((c) => ({ value: c.id, label: c.is_active ? c.name : `${c.name} (not in use)` }))}
                placeholder="None"
                emptyText="None"
              />
              <p className="text-xs text-archive mt-1">
                <Link to={`${list}/categories`} className={`text-copper-dark hover:text-ink underline rounded ${focusRing}`}>Patron categories</Link>{' '}
                are the library&apos;s own list.
              </p>
            </div>
            {field('registered_on', 'Registered on', { type: 'date' })}
            <div>
              {field('expires_on', 'Registration ends', { type: 'date', helpText: endHint })}
              {!isCreate && canEdit && patron?.expires_on && period ? (
                <button type="button" onClick={() => void renew()} className={`btn btn-secondary flex items-center gap-2 min-h-[44px] mt-2 ${focusRing}`}>
                  <RefreshCw size={18} aria-hidden="true" />
                  Renew for {formatPeriod(period).toLowerCase()}
                </button>
              ) : null}
            </div>
            {field('identity_checked_on', 'Identity checked on', {
              type: 'date', helpText: 'The day staff saw proof of who they are. The document itself is not kept.',
            })}
            {field('rules_accepted_on', 'Agreed to the rules on', {
              type: 'date', helpText: "The day they agreed to the library's rules for its readers.",
            })}
          </div>
        ))}
        {!isCreate && patron && section('pin', 'PIN', <KeyRound size={18} />, (
          <PatronPin
            orgId={orgId}
            patron={patron}
            canEdit={canEdit}
            onChanged={(p) => queryClient.setQueryData(['library-patron', orgId, p.patron_id], p)}
          />
        ))}
        {section('notes', 'Staff notes', <StickyNote size={18} />, (
          field('notes', 'Notes', { multiline: true, helpText: 'For staff only; never shown to the patron.' })
        ), !formData.notes && !isEditing)}

        {!isCreate && patron && (
          <>
            {useNewLayout && <SectionGroupDivider label="Admin" icon={History} />}
            {section('sharing', 'Sharing their data', <Share2 size={18} />, (
              <PatronSharing orgId={orgId} patronId={patron.patron_id} patronName={patron.display_name} canEdit={canEdit} />
            ))}
            {seesReads && section('reads', 'Who saw their details', <Eye size={18} />, (
              <PatronReads orgId={orgId} patronId={patron.patron_id} />
            ))}
            {section('history', 'Change history', <History size={18} />, (
              <RecordAuditHistory organizationId={orgId} entityType="library_patron" entityId={patron.patron_id} title="Change history" />
            ))}
          </>
        )}
      </div>

      {patron && (
        <ConfirmDialog
          isOpen={dialogs.showDeleteConfirm}
          onClose={() => dialogs.setShowDeleteConfirm(false)}
          onConfirm={async () => {
            dialogs.setShowDeleteConfirm(false);
            setFailure('');
            try {
              await deleteLibraryPatron(orgId, patron.patron_id);
              void queryClient.invalidateQueries({ queryKey: ['library-patrons', orgId] });
              void queryClient.invalidateQueries({ queryKey: ['library-types', orgId, 'patron-categories'] });
              navigate(list, { state: { announcement: `Deleted ${patron.display_name}.` } });
            } catch (err) {
              setFailure((err as Error).message);
            }
          }}
          title={`Delete ${patron.display_name}?`}
          message="Everything kept about them is deleted. Their history keeps only that they were registered and changed, by whom and when, and their past reading-room requests stay, without them, for the statistics. A patron with open requests, holds or loans can't be deleted until those are closed."
          confirmText="Delete patron"
          confirmStyle="danger"
        />
      )}
    </div>
  );

  if (useNewLayout && patron) {
    return (
      <WorkspaceErrorBoundary backUrl={list} backLabel="All patrons">
        <RecordDetailPageWrapper
          object={null}
          media={[]}
          sectionIds={ALL_SECTION_IDS.filter((id) => (
            (seesCirculation || !['loans', 'holds', 'requests', 'charges', 'notices'].includes(id)) && (seesReads || id !== 'reads')
          ))}
          sectionGroups={SECTION_GROUP_DEFS}
          sectionData={{
            identity: { family_name: formData.family_name, card_number: formData.card_number },
            contact: { email: formData.email, phone: formData.phone, address: formData.address },
            research: { affiliation: formData.affiliation, research_topic: formData.research_topic },
            registration: { registered_on: formData.registered_on },
            pin: { exists: true },
            notes: { notes: formData.notes },
            blocks: { exists: true },
            loans: { exists: true },
            holds: { exists: true },
            requests: { exists: true },
            charges: { exists: true },
            notices: { exists: true },
            sharing: { exists: true },
            reads: { exists: true },
            history: { exists: true },
          }}
          permissions={{ canCreateTask: false, canViewHistory: true, canDelete: hasPermission('library.patrons.delete') }}
          callbacks={{ onDelete: () => dialogs.setShowDeleteConfirm(true) }}
          isEditing={isEditing}
          onSectionNavigate={handleEnterEditMode}
          pageType="library_patron"
          enabled
          showHeader
          showRail={false}
          title={title}
          objectNumber={patron.blocked ? 'Blocked' : undefined}
          subtitle={standing || undefined}
          backUrl={list}
          backLabel="All patrons"
        >
          {content}
        </RecordDetailPageWrapper>
      </WorkspaceErrorBoundary>
    );
  }

  return (
    <WorkspaceErrorBoundary backUrl={list} backLabel="All patrons">
      {content}
    </WorkspaceErrorBoundary>
  );
}
