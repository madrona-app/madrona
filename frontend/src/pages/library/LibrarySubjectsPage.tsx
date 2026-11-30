import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, Tags } from 'lucide-react';
import {
  createLibrarySubject,
  deleteLibrarySubject,
  getLibrarySubject,
  getLibrarySubjects,
  SUBJECT_TYPES,
  SUBJECT_VOCABULARIES,
  subjectTypeLabel,
  updateLibrarySubject,
  vocabularyLabel,
  type LibrarySubject,
  type LibrarySubjectInput,
  type SubjectType,
  type SubjectVocabulary,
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
  subject_type: SubjectType;
  vocabulary: SubjectVocabulary;
  authority_id: string;
  notes: string;
}

const emptyDraft: Draft = { heading: '', subject_type: 'topical', vocabulary: 'lcsh', authority_id: '', notes: '' };

const toDraft = (s: LibrarySubject): Draft => ({
  heading: s.heading,
  subject_type: s.subject_type,
  vocabulary: s.vocabulary,
  authority_id: s.authority_id ?? '',
  notes: s.notes ?? '',
});

const toInput = (d: Draft): LibrarySubjectInput => ({
  heading: d.heading.trim(),
  subject_type: d.subject_type,
  vocabulary: d.vocabulary,
  authority_id: orNull(d.authority_id),
  notes: orNull(d.notes),
});

function SubjectForm({
  orgId, editing, onSaved, onDeleted, canDelete,
}: {
  orgId: string;
  editing: LibrarySubject | null;
  onSaved: (subject: LibrarySubject, created: boolean) => void;
  onDeleted: (subject: LibrarySubject) => void;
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
        ? await updateLibrarySubject(orgId, editing.subject_id, toInput(draft))
        : await createLibrarySubject(orgId, toInput(draft));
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
      await deleteLibrarySubject(orgId, editing.subject_id);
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
    <form onSubmit={(e) => void submit(e)} className="space-y-4" aria-label={editing ? `Edit ${editing.heading}` : 'New subject'}>
      {error && (
        <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}
      {text('heading', 'Heading', 'With its subdivisions: Blind -- Education -- History.')}
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-type`} className="block text-sm font-medium text-ink mb-1">Type</label>
          <select id={`${id}-type`} value={draft.subject_type} onChange={(e) => set('subject_type')(e.target.value)} className={fieldClass}>
            {SUBJECT_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${id}-vocab`} className="block text-sm font-medium text-ink mb-1">Vocabulary</label>
          <select id={`${id}-vocab`} value={draft.vocabulary} onChange={(e) => set('vocabulary')(e.target.value)} className={fieldClass}>
            {SUBJECT_VOCABULARIES.map((v) => <option key={v.value} value={v.value}>{v.label}</option>)}
          </select>
        </div>
      </div>
      {text('authority_id', 'Authority ID', 'Its identifier in that vocabulary, for example sh85014897.')}
      <div>
        <label htmlFor={`${id}-notes`} className="block text-sm font-medium text-ink mb-1">Notes</label>
        <textarea id={`${id}-notes`} rows={3} value={draft.notes} onChange={(e) => set('notes')(e.target.value)} className={fieldClass} />
      </div>
      <div className="flex flex-wrap gap-3 pt-2">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Saving…' : editing ? 'Save subject' : 'Add subject'}
        </button>
        {editing && canDelete && (
          <button type="button" onClick={() => setConfirmDelete(true)} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>
            Delete subject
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
            ? `This subject is on ${plural(editing.record_count, 'record', 'records')}, so it cannot be deleted until it is removed from them.`
            : 'The heading will be deleted from the subject list.'}
          confirmText="Delete subject"
          confirmStyle="danger"
        />
      )}
    </form>
  );
}

export default function LibrarySubjectsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const { hasPermission } = usePermissions();
  const queryClient = useQueryClient();
  const uid = useId();
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [subjectType, setSubjectType] = useState('');
  const [vocabulary, setVocabulary] = useState('');
  const [offset, setOffset] = useState(0);
  const [panel, setPanel] = useState<{ mode: 'new' } | { mode: 'edit'; subject: LibrarySubject } | null>(null);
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

  // ?edit=<subject_id> opens that subject, as linked from a record's subjects.
  useEffect(() => {
    if (!orgId || !editParam) return;
    let cancelled = false;
    getLibrarySubject(orgId, editParam)
      .then((subject) => { if (!cancelled) setPanel({ mode: 'edit', subject }); })
      .catch(() => { if (!cancelled) setAnnouncement('That subject was not found.'); });
    return () => { cancelled = true; };
  }, [orgId, editParam]);

  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ['library-subjects', orgId, debounced, subjectType, vocabulary, offset],
    queryFn: () => getLibrarySubjects(orgId!, {
      q: debounced || undefined, subject_type: subjectType || undefined, vocabulary: vocabulary || undefined,
      limit: LIMIT, offset,
    }),
    enabled: !!orgId,
    placeholderData: keepPreviousData,
  });

  const subjects = data?.items ?? [];
  const total = data?.total ?? 0;
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + LIMIT, total);
  const filtered = !!debounced || !!subjectType || !!vocabulary;

  const closePanel = () => {
    setPanel(null);
    if (editParam) {
      const next = new URLSearchParams(searchParams);
      next.delete('edit');
      setSearchParams(next, { replace: true });
    }
  };

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['library-subjects', orgId] });

  let status = '';
  if (data && !isFetching) {
    status = filtered
      ? `${plural(total, 'subject matches', 'subjects match')}${debounced ? ` “${debounced}”` : ''}.`
      : `${plural(total, 'subject', 'subjects')}.`;
  }

  return (
    <div className="max-w-6xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-3">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true">
              <Tags size={28} className="text-bark" />
            </div>
            <div>
              <h1 className="text-2xl font-semibold text-ink">Subjects</h1>
              <p className="text-sm text-archive mt-0.5">{data ? plural(total, 'subject', 'subjects') : 'Loading…'}</p>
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
              New subject
            </button>
          )}
        </div>
        <p className="text-sm text-archive leading-relaxed">
          The library&apos;s subject headings: topics, places, genres and periods, each from its vocabulary
          (LCSH, LCGFT, MeSH, FAST or a local list) with its identifier there when it has one.
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{announcement || status}</p>

      <div role="search" aria-label="Subjects" className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6 grid gap-4 sm:grid-cols-[2fr_1fr_1fr]">
        <div>
          <label htmlFor={`${uid}-search`} className="block text-sm font-medium text-ink mb-1">Search subjects</label>
          <input
            id={`${uid}-search`}
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-describedby={`${uid}-search-hint`}
            className={fieldClass}
          />
          <p id={`${uid}-search-hint`} className="text-xs text-archive mt-1">
            Matches the heading, or an authority identifier.
          </p>
        </div>
        <div>
          <label htmlFor={`${uid}-type`} className="block text-sm font-medium text-ink mb-1">Type</label>
          <select id={`${uid}-type`} value={subjectType} onChange={(e) => { setSubjectType(e.target.value); setOffset(0); }} className={fieldClass}>
            <option value="">All types</option>
            {SUBJECT_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${uid}-vocab`} className="block text-sm font-medium text-ink mb-1">Vocabulary</label>
          <select id={`${uid}-vocab`} value={vocabulary} onChange={(e) => { setVocabulary(e.target.value); setOffset(0); }} className={fieldClass}>
            <option value="">All vocabularies</option>
            {SUBJECT_VOCABULARIES.map((v) => <option key={v.value} value={v.value}>{v.label}</option>)}
          </select>
        </div>
      </div>

      {isLoading && !data ? (
        <div className="flex items-center justify-center min-h-[20vh]"><MadronaLoader label="Loading subjects…" /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load subjects: {(error as Error).message}
        </p>
      ) : subjects.length === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
          <h2 className="text-lg font-medium text-forest">{filtered ? 'No subjects match' : 'No subjects yet'}</h2>
        </div>
      ) : (
        <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
          <table className="w-full">
            <caption className="sr-only">Subjects by heading{total > LIMIT ? `, showing ${first} to ${last} of ${total}` : ''}</caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Heading</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Type</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Vocabulary</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Records</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {subjects.map((s) => (
                <tr key={s.subject_id} className="align-top">
                  <th scope="row" className="px-4 py-3 text-left font-normal">
                    <button
                      type="button"
                      onClick={() => setPanel({ mode: 'edit', subject: s })}
                      className={`text-left text-bark hover:text-copper-dark font-medium rounded ${focusRing}`}
                    >
                      {s.heading}
                    </button>
                  </th>
                  <td className="px-4 py-3 text-ink">{subjectTypeLabel(s.subject_type)}</td>
                  <td className="px-4 py-3 text-ink">
                    {vocabularyLabel(s.vocabulary)}
                    {s.authority_id && <div className="text-sm text-archive">{s.authority_id}</div>}
                  </td>
                  <td className="px-4 py-3 text-ink">{formatNumber(s.record_count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {data && total > LIMIT && (
        <nav aria-label="Subject pages" className="mt-6 flex items-center justify-between">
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
        title={panel?.mode === 'edit' ? panel.subject.heading : 'New subject'}
        subtitle={panel?.mode === 'edit' ? plural(panel.subject.record_count, 'record', 'records') : undefined}
        width="lg"
      >
        {panel && (panel.mode === 'new' || canEdit) && (
          <SubjectForm
            key={panel.mode === 'edit' ? panel.subject.subject_id : 'new'}
            orgId={orgId!}
            editing={panel.mode === 'edit' ? panel.subject : null}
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
            <div><dt className="font-medium text-ink">Type</dt><dd>{subjectTypeLabel(panel.subject.subject_type)}</dd></div>
            <div><dt className="font-medium text-ink">Vocabulary</dt><dd>{vocabularyLabel(panel.subject.vocabulary)}</dd></div>
            {panel.subject.authority_id && (
              <div><dt className="font-medium text-ink">Authority ID</dt><dd>{panel.subject.authority_id}</dd></div>
            )}
          </dl>
        )}
      </SlideOver>
    </div>
  );
}
