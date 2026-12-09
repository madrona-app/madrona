/**
 * The patron workspace's form, saved as it is edited, like the library record
 * and the Collections workspaces; a new patron is registered with a button.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { useUnifiedSectionState } from '../../../hooks/useUnifiedSectionState';
import { createLibraryPatron, libraryDeskPatronKey, updateLibraryPatron, type LibraryDeskPatron, type LibraryPatron } from '../../../lib/api/library';
import { addMonths } from '../../../lib/libraryDates';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { formatMoney } from '../../../components/library/fineText';
import {
  CHECKED_KEYS, CREATE_EXPANDED_SECTIONS, GROUP_ORDER, INITIAL_EXPANDED_SECTIONS, REGISTRATION_EXPANDED_SECTIONS, SECTION_GROUPS, toForm,
  toInput, validate, type CheckedKey, type Field, type FormData, type SaveStatus,
} from './types';

const SAVE_DELAY_MS = 1000;

export function usePatronForm({ orgId, patronId, patron, monthsOf }: {
  orgId: string | undefined;
  patronId: string | undefined;
  patron: LibraryPatron | undefined;
  /** A category's registration period in months, if it has one. */
  monthsOf: (categoryId: string) => number | null | undefined;
}) {
  const isCreate = !patronId;
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [formData, setFormData] = useState<FormData>(() => toForm(null));
  const [errors, setErrors] = useState<Partial<Record<CheckedKey, string>>>({});
  const [saveStatus, setSaveStatus] = useState<SaveStatus>('idle');
  const [lastSaved, setLastSaved] = useState<Date | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [refusals, setRefusals] = useState(0);
  // A new registration's end date follows its category and start until
  // someone sets one.
  const [endChosen, setEndChosen] = useState(false);
  const [savedSnapshot, setSavedSnapshot] = useState('');
  const formRef = useRef(formData);
  const savedRef = useRef('');
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => { formRef.current = formData; }, [formData]);
  useEffect(() => { savedRef.current = savedSnapshot; }, [savedSnapshot]);

  // The form starts from the patron once per patron, so a refetch never
  // overwrites what is being typed.
  const [formFor, setFormFor] = useState<string | null>(null);
  const formKey = patronId ?? 'new';
  if (formFor !== formKey && (isCreate || patron)) {
    const initial = toForm(isCreate ? null : patron!);
    setFormData(initial);
    setSavedSnapshot(JSON.stringify(initial));
    setEndChosen(!isCreate);
    setFormFor(formKey);
  }

  const hasUnsavedChanges = JSON.stringify(formData) !== savedSnapshot;

  const save = useCallback(async () => {
    if (isCreate || !orgId || !patronId) return;
    if (timer.current) clearTimeout(timer.current);
    const draft = formRef.current;
    const found = validate(draft);
    setErrors(found);
    if (Object.keys(found).length) {
      setSaveStatus('error');
      setErrorMessage('Not saved yet: correct the fields marked below.');
      return;
    }
    const snapshot = JSON.stringify(draft);
    if (snapshot === savedRef.current) {
      setErrorMessage(null);
      setSaveStatus((s) => (s === 'error' ? 'idle' : s));
      return;
    }
    setSaveStatus('saving');
    setErrorMessage(null);
    try {
      const updated = await updateLibraryPatron(orgId, patronId, toInput(draft));
      savedRef.current = snapshot;
      setSavedSnapshot(snapshot);
      queryClient.setQueryData(['library-patron', orgId, patronId], updated);
      void queryClient.invalidateQueries({ queryKey: ['library-patrons', orgId] });
      void queryClient.invalidateQueries({ queryKey: libraryDeskPatronKey(orgId, patronId) });
      void queryClient.invalidateQueries({ queryKey: ['library-types', orgId, 'patron-categories'] });
      setSaveStatus('saved');
      setLastSaved(new Date());
    } catch (err) {
      setSaveStatus('error');
      setErrorMessage(`Could not save: ${(err as Error).message}`);
    }
  }, [isCreate, orgId, patronId, queryClient]);

  const updateField = useCallback((field: Field, value: string) => {
    let next = { ...formRef.current, [field]: value };
    if (field === 'expires_on') setEndChosen(true);
    if (isCreate && !endChosen && field !== 'expires_on' && (field === 'category_id' || field === 'registered_on') && next.registered_on) {
      const months = monthsOf(next.category_id);
      next = { ...next, expires_on: months ? addMonths(next.registered_on, months) : '' };
    }
    // At once, not on the next render: a select saves in the same event as its change.
    formRef.current = next;
    setFormData(next);
    if (isCreate) return;
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => { void save(); }, SAVE_DELAY_MS);
  }, [isCreate, endChosen, monthsOf, save]);

  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  useEffect(() => {
    if (!hasUnsavedChanges || isCreate) return undefined;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [hasUnsavedChanges, isCreate]);

  /** After a renewal: its end date, as saved. */
  const renewed = useCallback((p: LibraryPatron) => {
    const next = { ...formRef.current, expires_on: p.expires_on ?? '' };
    formRef.current = next;
    setFormData(next);
    const snapshot = JSON.stringify({ ...JSON.parse(savedRef.current || '{}'), expires_on: p.expires_on ?? '' });
    savedRef.current = snapshot;
    setSavedSnapshot(snapshot);
  }, []);

  const register = useCallback(async () => {
    if (!orgId) return;
    const found = validate(formRef.current);
    setErrors(found);
    if (Object.keys(found).length) {
      setSaveStatus('error');
      setErrorMessage(`Correct ${Object.keys(found).length === 1 ? 'this' : 'these'} before registering the patron.`);
      setRefusals((n) => n + 1);
      return;
    }
    setSaveStatus('saving');
    setErrorMessage(null);
    try {
      const created = await createLibraryPatron(orgId, toInput(formRef.current));
      void queryClient.invalidateQueries({ queryKey: ['library-patrons', orgId] });
      void queryClient.invalidateQueries({ queryKey: ['library-types', orgId, 'patron-categories'] });
      queryClient.setQueryData(['library-patron', orgId, created.patron_id], created);
      navigate(`/organizations/${orgId}/library/patrons/${created.patron_id}`, {
        replace: true, state: { announcement: `Registered ${created.display_name}.` },
      });
    } catch (err) {
      setSaveStatus('error');
      setErrorMessage(`Could not register the patron: ${(err as Error).message}`);
    }
  }, [orgId, queryClient, navigate]);

  return {
    formData, updateField, save, register, renewed, errors, saveStatus, lastSaved, errorMessage, hasUnsavedChanges,
    firstError: CHECKED_KEYS.find((k) => errors[k]), refusals,
  };
}

export function usePatronSections({ orgId, patronId, seesCirculation, isEditing, setIsEditing, canEdit, hasUnsavedChanges, save }: {
  orgId: string | undefined;
  patronId: string | undefined;
  seesCirculation: boolean;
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
    initialExpandedSections: !patronId ? CREATE_EXPANDED_SECTIONS : seesCirculation ? INITIAL_EXPANDED_SECTIONS : REGISTRATION_EXPANDED_SECTIONS,
    editMode: {
      basePath: `/organizations/${orgId}/library/patrons/${patronId}`,
      isEditing,
      setIsEditing,
      canEdit,
      isCreateMode: !patronId,
      hasUnsavedChanges,
      onSaveBeforeExit: () => { void save(); },
      onExitEditMode: () => queryClient.invalidateQueries({ queryKey: ['library-patron', orgId, patronId] }),
    },
  });
}

const parts = (items: (string | null | undefined | false)[]) => items.filter(Boolean).join(' · ') || undefined;

/** What a closed section shows beside its title. */
export function useSectionSummaries(f: FormData, categoryName: string | undefined): Record<string, string | undefined> {
  return useMemo(() => ({
    identity: parts([[f.family_name, f.given_names].filter(Boolean).join(', '), f.card_number && `Card ${f.card_number}`]),
    contact: parts([f.email, f.phone]),
    research: parts([f.affiliation, f.research_topic && (f.research_topic.length > 40 ? `${f.research_topic.slice(0, 40)}…` : f.research_topic)]),
    registration: parts([categoryName, f.expires_on ? `until ${formatDayShort(f.expires_on)}` : 'does not end']),
    notes: f.notes ? (f.notes.length > 60 ? `${f.notes.slice(0, 60)}…` : f.notes) : undefined,
  }), [f, categoryName]);
}

/** The same, of what they have and want from the library. */
export function circulationSummaries(p: LibraryDeskPatron): Record<string, string> {
  return {
    loans: parts([`${formatNumber(p.on_loan)} on loan`, p.overdue > 0 && `${formatNumber(p.overdue)} overdue`])!,
    holds: parts([
      p.holds_ready.length > 0 && `${formatNumber(p.holds_ready.length)} to collect`,
      p.holds_waiting > 0 && `${formatNumber(p.holds_waiting)} waiting`,
    ]) ?? 'None',
    charges: Number(p.owed) > 0 ? `${formatMoney(p.owed, p.currency)} owed` : 'Nothing owed',
  };
}
