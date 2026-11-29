import { useId, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import {
  addBibName,
  addBibSubject,
  createLibraryName,
  createLibrarySubject,
  getLibraryNames,
  getLibrarySubjects,
  NAME_ROLES,
  NAME_TYPES,
  nameRoleLabel,
  nameTypeLabel,
  removeBibName,
  removeBibSubject,
  SUBJECT_VOCABULARIES,
  vocabularyLabel,
  type BibName,
  type BibSubject,
  type LibraryName,
  type LibrarySubject,
  type NameRole,
  type NameType,
  type SubjectVocabulary,
} from '../../lib/api/library';
import { RecordSearch } from '../collections/research-visits/RecordSearch';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

interface Props {
  orgId: string;
  recordId: string;
  subjects: BibSubject[];
  names: BibName[];
  canEdit: boolean;
  /** May create new names and subjects (library.create). */
  canCreate?: boolean;
}

function nameDetail(n: { name_type?: string | null; dates?: string | null }) {
  return [n.dates, n.name_type && n.name_type !== 'personal' ? nameTypeLabel(n.name_type).toLowerCase() : null]
    .filter(Boolean).join(', ');
}

function subjectDetail(s: { vocabulary?: string | null; authority_id?: string | null }) {
  if (!s.vocabulary) return '';
  return s.authority_id ? `${vocabularyLabel(s.vocabulary)} ${s.authority_id}` : vocabularyLabel(s.vocabulary);
}

/**
 * Names and subjects on a library record, from the library's own name and
 * subject authorities. Headings are found with the same plain
 * search-and-pick control the research visit log uses (a search field, a
 * Search button and a list of results), not a combobox. A heading that is not
 * in the authority file yet can be added and put on the record in one step.
 */
export function LibraryAuthorityLinks({ orgId, recordId, subjects, names, canEdit, canCreate = false }: Props) {
  const id = useId();
  const queryClient = useQueryClient();
  const subjectsHeadingRef = useRef<HTMLHeadingElement>(null);
  const namesHeadingRef = useRef<HTMLHeadingElement>(null);
  const subjectSearchRef = useRef<HTMLInputElement>(null);
  const nameSearchRef = useRef<HTMLInputElement>(null);
  const [announcement, setAnnouncement] = useState('');
  const [error, setError] = useState('');
  const [role, setRole] = useState<NameRole>('author');
  const [newName, setNewName] = useState({ heading: '', name_type: 'personal' as NameType, lcnaf_id: '' });
  const [newSubject, setNewSubject] = useState({ heading: '', vocabulary: 'lcsh' as SubjectVocabulary, authority_id: '' });
  const [busy, setBusy] = useState<'name' | 'subject' | null>(null);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['library-record', orgId, recordId] });
  const linkedSubjects = new Set(subjects.map((s) => s.subject_id));

  const addSubject = async (s: LibrarySubject) => {
    setError('');
    try {
      await addBibSubject(orgId, recordId, s.subject_id);
      await refresh();
      setAnnouncement(`Added subject ${s.heading}.`);
      subjectSearchRef.current?.focus();
    } catch (err) {
      setError(`Could not add subject ${s.heading}: ${(err as Error).message}`);
      throw err;
    }
  };

  const removeSubject = async (s: BibSubject) => {
    setError('');
    try {
      await removeBibSubject(orgId, recordId, s.link_id);
      await refresh();
      setAnnouncement(`Removed subject ${s.heading}.`);
      subjectsHeadingRef.current?.focus();
    } catch (err) {
      setError(`Could not remove subject ${s.heading}: ${(err as Error).message}`);
    }
  };

  const addName = async (n: LibraryName) => {
    setError('');
    try {
      await addBibName(orgId, recordId, n.name_id, role);
      await refresh();
      setAnnouncement(`Added ${n.heading} as ${nameRoleLabel(role).toLowerCase()}.`);
      nameSearchRef.current?.focus();
    } catch (err) {
      setError(`Could not add ${n.heading}: ${(err as Error).message}`);
      throw err;
    }
  };

  const removeName = async (n: BibName) => {
    setError('');
    try {
      await removeBibName(orgId, recordId, n.link_id);
      await refresh();
      setAnnouncement(`Removed ${n.heading}, ${nameRoleLabel(n.role).toLowerCase()}.`);
      namesHeadingRef.current?.focus();
    } catch (err) {
      setError(`Could not remove ${n.heading}: ${(err as Error).message}`);
    }
  };

  const createAndAddName = async (e: FormEvent) => {
    e.preventDefault();
    const heading = newName.heading.trim();
    if (!heading) return;
    setError('');
    setBusy('name');
    let created: LibraryName;
    try {
      created = await createLibraryName(orgId, {
        heading, name_type: newName.name_type, lcnaf_id: newName.lcnaf_id.trim() || null,
      });
    } catch (err) {
      setError(`Could not create the name ${heading}: ${(err as Error).message}`);
      setBusy(null);
      return;
    }
    try {
      await addName(created);
      setNewName({ heading: '', name_type: 'personal', lcnaf_id: '' });
    } catch {
      // addName has reported it; the new heading stays in the name list.
    } finally {
      setBusy(null);
    }
  };

  const createAndAddSubject = async (e: FormEvent) => {
    e.preventDefault();
    const heading = newSubject.heading.trim();
    if (!heading) return;
    setError('');
    setBusy('subject');
    let created: LibrarySubject;
    try {
      created = await createLibrarySubject(orgId, {
        heading, vocabulary: newSubject.vocabulary, authority_id: newSubject.authority_id.trim() || null,
      });
    } catch (err) {
      setError(`Could not create the subject ${heading}: ${(err as Error).message}`);
      setBusy(null);
      return;
    }
    try {
      await addSubject(created);
      setNewSubject({ heading: '', vocabulary: 'lcsh', authority_id: '' });
    } catch {
      // addSubject has reported it; the new heading stays in the subject list.
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>
      {error && (
        <p role="alert" className="lg:col-span-2 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}

      <section aria-labelledby={`${id}-names`} className="bg-parchment border border-lichen rounded-lg p-6">
        <h2 id={`${id}-names`} ref={namesHeadingRef} tabIndex={-1} className="text-lg font-semibold text-forest mb-3 focus:outline-none">
          Names
        </h2>
        {names.length === 0 ? (
          <p className="text-sm text-archive mb-4">No names linked yet.</p>
        ) : (
          <ul aria-label="Names on this record" className="mb-4 divide-y divide-lichen border border-lichen rounded-lg">
            {names.map((n) => (
              <li key={n.link_id} className="flex items-center justify-between gap-3 px-3 py-2">
                <span className="text-sm text-ink">
                  <Link to={`/organizations/${orgId}/library/names?edit=${n.name_id}`} className={`text-bark hover:text-copper-dark rounded ${focusRing}`}>
                    {n.heading || 'Unnamed heading'}
                  </Link>
                  <span className="text-archive">, {nameRoleLabel(n.role).toLowerCase()}</span>
                  {nameDetail(n) && <span className="text-archive"> ({nameDetail(n)})</span>}
                </span>
                {canEdit && (
                  <button
                    type="button"
                    onClick={() => void removeName(n)}
                    aria-label={`Remove ${n.heading}, ${nameRoleLabel(n.role).toLowerCase()}`}
                    className={`btn btn-tertiary min-h-[44px] text-semantic-error shrink-0 ${focusRing}`}
                  >
                    Remove
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {canEdit && (
          <div className="border-t border-lichen pt-4 space-y-3">
            <h3 className="text-base font-medium text-forest">Add a name</h3>
            <div>
              <label htmlFor={`${id}-role`} className="block text-sm font-medium text-ink mb-1">Role</label>
              <select id={`${id}-role`} value={role} onChange={(e) => setRole(e.target.value as NameRole)} className={fieldClass}>
                {NAME_ROLES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
              </select>
            </div>
            <RecordSearch<LibraryName>
              label="Find a name heading"
              noun="name"
              inputRef={nameSearchRef}
              search={async (term) => (await getLibraryNames(orgId, { q: term, limit: 10 })).items}
              getId={(n) => n.name_id}
              renderItem={(n) => (
                <>
                  <span className="font-medium">{n.heading}</span>
                  {nameDetail(n) && <span className="text-archive"> ({nameDetail(n)})</span>}
                  {n.lcnaf_id && <span className="text-archive"> LC {n.lcnaf_id}</span>}
                </>
              )}
              pickText="Add"
              pickLabel={(n) => `Add ${n.heading} as ${nameRoleLabel(role).toLowerCase()}`}
              onPick={addName}
            />
            {canCreate && (
              <details className="border border-lichen rounded-lg">
                <summary className={`cursor-pointer px-3 py-2 text-sm font-medium text-bark rounded-lg ${focusRing}`}>
                  Not in the list? Add a new name
                </summary>
                <form onSubmit={createAndAddName} className="p-3 space-y-3" aria-label="New name">
                  <div>
                    <label htmlFor={`${id}-new-name`} className="block text-sm font-medium text-ink mb-1">Heading</label>
                    <input
                      id={`${id}-new-name`}
                      value={newName.heading}
                      onChange={(e) => setNewName((d) => ({ ...d, heading: e.target.value }))}
                      aria-describedby={`${id}-new-name-hint`}
                      required
                      className={fieldClass}
                    />
                    <p id={`${id}-new-name-hint`} className="text-xs text-archive mt-1">
                      As catalogued, surname first for a person: Keller, Helen, 1880-1968.
                    </p>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div>
                      <label htmlFor={`${id}-new-name-type`} className="block text-sm font-medium text-ink mb-1">Type</label>
                      <select
                        id={`${id}-new-name-type`}
                        value={newName.name_type}
                        onChange={(e) => setNewName((d) => ({ ...d, name_type: e.target.value as NameType }))}
                        className={fieldClass}
                      >
                        {NAME_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                      </select>
                    </div>
                    <div>
                      <label htmlFor={`${id}-new-name-lc`} className="block text-sm font-medium text-ink mb-1">LC name authority ID</label>
                      <input
                        id={`${id}-new-name-lc`}
                        value={newName.lcnaf_id}
                        onChange={(e) => setNewName((d) => ({ ...d, lcnaf_id: e.target.value }))}
                        className={fieldClass}
                      />
                    </div>
                  </div>
                  <button type="submit" disabled={busy === 'name'} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
                    {busy === 'name' ? 'Adding…' : `Add name as ${nameRoleLabel(role).toLowerCase()}`}
                  </button>
                </form>
              </details>
            )}
          </div>
        )}
      </section>

      <section aria-labelledby={`${id}-subjects`} className="bg-parchment border border-lichen rounded-lg p-6">
        <h2 id={`${id}-subjects`} ref={subjectsHeadingRef} tabIndex={-1} className="text-lg font-semibold text-forest mb-3 focus:outline-none">
          Subjects
        </h2>
        {subjects.length === 0 ? (
          <p className="text-sm text-archive mb-4">No subjects linked yet.</p>
        ) : (
          <ul aria-label="Subjects on this record" className="mb-4 divide-y divide-lichen border border-lichen rounded-lg">
            {subjects.map((s) => (
              <li key={s.link_id} className="flex items-center justify-between gap-3 px-3 py-2">
                <span className="text-sm text-ink">
                  <Link to={`/organizations/${orgId}/library/subjects?edit=${s.subject_id}`} className={`text-bark hover:text-copper-dark rounded ${focusRing}`}>
                    {s.heading || 'Unnamed heading'}
                  </Link>
                  {subjectDetail(s) && <span className="text-archive"> ({subjectDetail(s)})</span>}
                </span>
                {canEdit && (
                  <button
                    type="button"
                    onClick={() => void removeSubject(s)}
                    aria-label={`Remove subject ${s.heading}`}
                    className={`btn btn-tertiary min-h-[44px] text-semantic-error shrink-0 ${focusRing}`}
                  >
                    Remove
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {canEdit && (
          <div className="border-t border-lichen pt-4 space-y-3">
            <h3 className="text-base font-medium text-forest">Add a subject</h3>
            <RecordSearch<LibrarySubject>
              label="Find a subject heading"
              noun="subject"
              inputRef={subjectSearchRef}
              search={async (term) => (await getLibrarySubjects(orgId, { q: term, limit: 10 })).items}
              getId={(s) => s.subject_id}
              excludeIds={linkedSubjects}
              renderItem={(s) => (
                <>
                  <span className="font-medium">{s.heading}</span>
                  {subjectDetail(s) && <span className="text-archive"> ({subjectDetail(s)})</span>}
                </>
              )}
              pickText="Add"
              pickLabel={(s) => `Add subject ${s.heading}`}
              onPick={addSubject}
            />
            {canCreate && (
              <details className="border border-lichen rounded-lg">
                <summary className={`cursor-pointer px-3 py-2 text-sm font-medium text-bark rounded-lg ${focusRing}`}>
                  Not in the list? Add a new subject
                </summary>
                <form onSubmit={createAndAddSubject} className="p-3 space-y-3" aria-label="New subject">
                  <div>
                    <label htmlFor={`${id}-new-subject`} className="block text-sm font-medium text-ink mb-1">Heading</label>
                    <input
                      id={`${id}-new-subject`}
                      value={newSubject.heading}
                      onChange={(e) => setNewSubject((d) => ({ ...d, heading: e.target.value }))}
                      aria-describedby={`${id}-new-subject-hint`}
                      required
                      className={fieldClass}
                    />
                    <p id={`${id}-new-subject-hint`} className="text-xs text-archive mt-1">
                      With its subdivisions: Blind -- Education -- History.
                    </p>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div>
                      <label htmlFor={`${id}-new-subject-vocab`} className="block text-sm font-medium text-ink mb-1">Vocabulary</label>
                      <select
                        id={`${id}-new-subject-vocab`}
                        value={newSubject.vocabulary}
                        onChange={(e) => setNewSubject((d) => ({ ...d, vocabulary: e.target.value as SubjectVocabulary }))}
                        className={fieldClass}
                      >
                        {SUBJECT_VOCABULARIES.map((v) => <option key={v.value} value={v.value}>{v.label}</option>)}
                      </select>
                    </div>
                    <div>
                      <label htmlFor={`${id}-new-subject-id`} className="block text-sm font-medium text-ink mb-1">Authority ID</label>
                      <input
                        id={`${id}-new-subject-id`}
                        value={newSubject.authority_id}
                        onChange={(e) => setNewSubject((d) => ({ ...d, authority_id: e.target.value }))}
                        className={fieldClass}
                      />
                    </div>
                  </div>
                  <button type="submit" disabled={busy === 'subject'} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
                    {busy === 'subject' ? 'Adding…' : 'Add subject'}
                  </button>
                </form>
              </details>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
