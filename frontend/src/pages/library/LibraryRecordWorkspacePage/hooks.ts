/**
 * The library record workspace's description: its form, saved as it is
 * edited (a second after the last change, and when a field is left), as in
 * the Collections workspaces; a new record is created with a button.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { useUnifiedSectionState } from '../../../hooks/useUnifiedSectionState';
import { createBibRecord, recordTypeLabel, updateBibRecord, type BibRecord } from '../../../lib/api/library';
import {
  CHECKED_KEYS, GROUP_ORDER, INITIAL_EXPANDED_SECTIONS, SECTION_GROUPS, emptyForm, fromRecord, toInput, validate,
  type CheckedKey, type FormData, type SaveStatus,
} from './types';

const SAVE_DELAY_MS = 1000;

export function useRecordForm({ orgId, recordId, record }: {
  orgId: string | undefined;
  recordId: string | undefined;
  record: BibRecord | undefined;
}) {
  const isCreate = !recordId;
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const hidden = useMemo(() => new Set(record?._restricted_fields ?? []), [record?._restricted_fields]);

  const [formData, setFormData] = useState<FormData>(emptyForm);
  const [errors, setErrors] = useState<Partial<Record<CheckedKey, string>>>({});
  const [saveStatus, setSaveStatus] = useState<SaveStatus>('idle');
  const [lastSaved, setLastSaved] = useState<Date | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  // Counts refusals of a create, so each one moves focus to the field to correct.
  const [refusals, setRefusals] = useState(0);
  // What was last saved, as JSON. The refs carry the form and that snapshot
  // into the save, which runs from timers and blur events.
  const [savedSnapshot, setSavedSnapshot] = useState('');
  const formRef = useRef(formData);
  const savedRef = useRef('');
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => { formRef.current = formData; }, [formData]);
  useEffect(() => { savedRef.current = savedSnapshot; }, [savedSnapshot]);

  // The form starts from the record once per record, so a refetch after a
  // holding or a name changes never overwrites what is being typed.
  const [formFor, setFormFor] = useState<string | null>(null);
  const formKey = recordId ?? 'new';
  if (formFor !== formKey && (isCreate || record)) {
    const initial = isCreate ? emptyForm() : fromRecord(record!);
    setFormData(initial);
    setSavedSnapshot(JSON.stringify(initial));
    setFormFor(formKey);
  }

  const hasUnsavedChanges = JSON.stringify(formData) !== savedSnapshot;

  const save = useCallback(async () => {
    if (isCreate || !orgId || !recordId) return;
    if (timer.current) clearTimeout(timer.current);
    const draft = formRef.current;
    const found = validate(draft, hidden);
    setErrors(found);
    if (Object.keys(found).length) {
      setSaveStatus('error');
      setErrorMessage('Not saved yet: correct the fields marked below.');
      return;
    }
    const snapshot = JSON.stringify(draft);
    if (snapshot === savedRef.current) {
      // Put back as it was saved: nothing to send, and nothing wrong now.
      setErrorMessage(null);
      setSaveStatus((s) => (s === 'error' ? 'idle' : s));
      return;
    }
    setSaveStatus('saving');
    setErrorMessage(null);
    try {
      const updated = await updateBibRecord(orgId, recordId, toInput(draft, hidden));
      savedRef.current = snapshot;
      setSavedSnapshot(snapshot);
      // Other sections read the record: keep their copy current without
      // resetting the form.
      queryClient.setQueryData(['library-record', orgId, recordId], (old: BibRecord | undefined) => ({ ...old, ...updated }));
      void queryClient.invalidateQueries({ queryKey: ['library-records', orgId] });
      setSaveStatus('saved');
      setLastSaved(new Date());
    } catch (err) {
      setSaveStatus('error');
      setErrorMessage(`Could not save: ${(err as Error).message}`);
    }
  }, [isCreate, orgId, recordId, hidden, queryClient]);

  const updateField = useCallback(<K extends keyof FormData>(field: K, value: FormData[K]) => {
    // At once, not on the next render: a checkbox or a select saves in the
    // same event as its change, and must save the new value.
    formRef.current = { ...formRef.current, [field]: value };
    setFormData((prev) => ({ ...prev, [field]: value }));
    if (isCreate) return;
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => { void save(); }, SAVE_DELAY_MS);
  }, [isCreate, save]);

  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  // Leaving with a change not yet saved: say so before the page goes.
  useEffect(() => {
    if (!hasUnsavedChanges || isCreate) return undefined;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [hasUnsavedChanges, isCreate]);

  const create = useCallback(async () => {
    if (!orgId) return;
    const found = validate(formRef.current, hidden);
    setErrors(found);
    if (Object.keys(found).length) {
      setSaveStatus('error');
      setErrorMessage(`Correct ${Object.keys(found).length === 1 ? 'this' : 'these'} before creating the record.`);
      setRefusals((n) => n + 1);
      return;
    }
    setSaveStatus('saving');
    setErrorMessage(null);
    try {
      const created = await createBibRecord(orgId, toInput(formRef.current, hidden));
      void queryClient.invalidateQueries({ queryKey: ['library-records', orgId] });
      navigate(`/organizations/${orgId}/library/${created.bib_record_id}`, {
        replace: true,
        state: { announce: 'Library record created. You can now add names, subjects, holdings and copies.' },
      });
    } catch (err) {
      setSaveStatus('error');
      setErrorMessage(`Could not create the record: ${(err as Error).message}`);
    }
  }, [orgId, hidden, queryClient, navigate]);

  return {
    formData, updateField, save, create, errors, hidden, saveStatus, lastSaved, errorMessage, hasUnsavedChanges,
    firstError: CHECKED_KEYS.find((k) => errors[k]), refusals,
  };
}

const DESCRIPTION_OPEN: Record<string, boolean> = Object.fromEntries(
  Object.entries(SECTION_GROUPS).map(([id, group]) => [id, group === 'description']),
);

export function useRecordSections({ orgId, recordId, isEditing, setIsEditing, canEdit, hasUnsavedChanges, save }: {
  orgId: string | undefined;
  recordId: string | undefined;
  isEditing: boolean;
  setIsEditing: (editing: boolean) => void;
  canEdit: boolean;
  hasUnsavedChanges: boolean;
  save: () => Promise<void>;
}) {
  const queryClient = useQueryClient();
  return useUnifiedSectionState({
    sectionGroups: SECTION_GROUPS,
    groupOrder: GROUP_ORDER,
    initialExpandedSections: recordId ? INITIAL_EXPANDED_SECTIONS : DESCRIPTION_OPEN,
    editMode: {
      basePath: `/organizations/${orgId}/library/${recordId}`,
      isEditing,
      setIsEditing,
      canEdit,
      isCreateMode: !recordId,
      hasUnsavedChanges,
      onSaveBeforeExit: () => { void save(); },
      onExitEditMode: () => queryClient.invalidateQueries({ queryKey: ['library-record', orgId, recordId] }),
    },
  });
}

const parts = (items: (string | null | undefined | false)[]) => items.filter(Boolean).join(' · ') || undefined;
const truncate = (s: string, max = 60) => (s.length > max ? `${s.slice(0, max)}…` : s);
const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** What a closed section shows beside its title. */
export function useSectionSummaries(f: FormData, record: BibRecord | undefined): Record<string, string | undefined> {
  return useMemo(() => {
    const holdings = record?.holdings ?? [];
    const items = holdings.reduce((n, h) => n + h.items.length, 0);
    return {
      title: parts([recordTypeLabel(f.record_type), f.title && truncate(f.title)]),
      publication: parts([f.place, f.publisher, f.date_display]),
      physical: parts([f.extent, f.language, f.series_statement && truncate(f.series_statement, 40)]),
      identifiers: parts([f.isbn && `ISBN ${f.isbn}`, f.lccn && `LCCN ${f.lccn}`, f.call_number]),
      notes: f.notes ? truncate(f.notes) : undefined,
      catalog: f.suppressed ? 'Hidden from the public catalog' : 'Shown in the public catalog',
      names: record?.names?.length ? count(record.names.length, 'name', 'names') : undefined,
      subjects: record?.subjects?.length ? count(record.subjects.length, 'subject', 'subjects') : undefined,
      holdings: holdings.length ? parts([count(holdings.length, 'holding', 'holdings'), count(items, 'copy', 'copies')]) : undefined,
      copy_notes: record?.copy_notes?.length ? count(record.copy_notes.length, 'note', 'notes') : undefined,
    };
  }, [f, record]);
}

/** Whether a section has anything in it: empty ones close to a single line. */
export function useHasContent(f: FormData, record: BibRecord | undefined): Record<string, boolean> {
  return useMemo(() => ({
    title: true,
    publication: !!(f.place || f.publisher || f.date_display || f.date_earliest || f.date_latest),
    physical: !!(f.extent || f.language || f.series_statement || f.format_notes),
    identifiers: !!(f.isbn || f.issn || f.lccn || f.oclc_number || f.call_number),
    notes: !!f.notes,
    catalog: true,
    names: !!record?.names?.length,
    subjects: !!record?.subjects?.length,
    holdings: !!record?.holdings?.length,
    holds: true,
    copy_notes: !!record?.copy_notes?.length,
    media: true,
    history: true,
  }), [f, record]);
}
