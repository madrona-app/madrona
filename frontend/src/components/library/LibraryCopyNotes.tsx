import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  addBibCopyNote,
  COPY_NOTE_TYPES,
  copyNotePrivateByDefault,
  copyNoteTypeLabel,
  deleteBibCopyNote,
  updateBibCopyNote,
  type BibCopyNote,
  type BibCopyNoteInput,
  type BibHolding,
  type CopyNoteType,
} from '../../lib/api/library';
import ConfirmDialog from '../ConfirmDialog';
import { AddArea } from './AddArea';
import { holdingLabel, itemLabel } from './labels';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark aria-[invalid=true]:border-semantic-error';

/** "", "h:<holding id>" or "i:<item id>": what a note is about, as one select value. */
type Scope = string;

type Draft = {
  note_type: CopyNoteType;
  text: string;
  materials_specified: string;
  is_private: boolean;
  scope: Scope;
};

const emptyDraft = (): Draft => ({
  note_type: 'provenance', text: '', materials_specified: '', is_private: copyNotePrivateByDefault('provenance'), scope: '',
});

function draftOf(n: BibCopyNote): Draft {
  return {
    note_type: n.note_type,
    text: n.text,
    materials_specified: n.materials_specified ?? '',
    is_private: n.is_private,
    scope: n.item_id ? `i:${n.item_id}` : n.holding_id ? `h:${n.holding_id}` : '',
  };
}

function inputOf(d: Draft): BibCopyNoteInput {
  return {
    note_type: d.note_type,
    text: d.text.trim(),
    materials_specified: d.materials_specified.trim() || null,
    is_private: d.is_private,
    holding_id: d.scope.startsWith('h:') ? d.scope.slice(2) : null,
    item_id: d.scope.startsWith('i:') ? d.scope.slice(2) : null,
  };
}

function NoteForm({
  heading, holdings, initial, submitText, onSave, onCancel, cancelLabel, focusOnMount, isNew = false,
}: {
  heading: string;
  holdings: BibHolding[];
  initial: Draft;
  submitText: string;
  onSave: (input: BibCopyNoteInput) => Promise<void>;
  onCancel?: () => void;
  cancelLabel?: string;
  focusOnMount?: boolean;
  /** A new note: the staff-only box follows its kind until someone ticks or clears it. */
  isNew?: boolean;
}) {
  const id = useId();
  const [draft, setDraft] = useState<Draft>(initial);
  const [privacyChosen, setPrivacyChosen] = useState(!isNew);
  const [textError, setTextError] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const firstRef = useRef<HTMLSelectElement>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (focusOnMount) firstRef.current?.focus();
  }, [focusOnMount]);

  const kind = COPY_NOTE_TYPES.find((t) => t.value === draft.note_type) ?? COPY_NOTE_TYPES[0];

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!draft.text.trim()) {
      setTextError('Enter the note.');
      textRef.current?.focus();
      return;
    }
    setTextError('');
    setSaving(true);
    try {
      await onSave(inputOf(draft));
    } catch (err) {
      setError(`Could not save the note: ${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <form noValidate onSubmit={submit} aria-labelledby={`${id}-heading`} className="border-t border-lichen pt-4 mt-4 space-y-3">
      <h3 id={`${id}-heading`} className="text-base font-medium text-forest">{heading}</h3>
      {error && (
        <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-type`} className="block text-sm font-medium text-ink mb-1">Kind of note</label>
          <select
            id={`${id}-type`}
            ref={firstRef}
            value={draft.note_type}
            onChange={(e) => {
              const note_type = e.target.value as CopyNoteType;
              setDraft((d) => ({
                ...d, note_type, is_private: privacyChosen ? d.is_private : copyNotePrivateByDefault(note_type),
              }));
            }}
            aria-describedby={`${id}-type-hint`}
            className={fieldClass}
          >
            {COPY_NOTE_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </select>
          <p id={`${id}-type-hint`} className="text-xs text-archive mt-1">{kind.hint}</p>
        </div>
        <div>
          <label htmlFor={`${id}-scope`} className="block text-sm font-medium text-ink mb-1">About</label>
          <select
            id={`${id}-scope`}
            value={draft.scope}
            onChange={(e) => setDraft((d) => ({ ...d, scope: e.target.value }))}
            className={fieldClass}
          >
            <option value="">The library&apos;s copy of this record</option>
            {holdings.map((h, hi) => (
              <optgroup key={h.holding_id} label={holdingLabel(h, hi)}>
                <option value={`h:${h.holding_id}`}>The whole holding</option>
                {h.items.map((item, ii) => (
                  <option key={item.item_id} value={`i:${item.item_id}`}>
                    {itemLabel(item, ii).replace(/^item/, 'Item')}
                    {item.copy_number ? `, copy ${item.copy_number}` : ''}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </div>
        <div className="sm:col-span-2">
          <label htmlFor={`${id}-text`} className="block text-sm font-medium text-ink mb-1">
            Note<span aria-hidden="true" className="text-semantic-error"> *</span>
          </label>
          <textarea
            id={`${id}-text`}
            ref={textRef}
            rows={3}
            required
            value={draft.text}
            onChange={(e) => setDraft((d) => ({ ...d, text: e.target.value }))}
            aria-invalid={textError ? true : undefined}
            aria-describedby={textError ? `${id}-text-error` : undefined}
            className={fieldClass}
          />
          {textError && <p id={`${id}-text-error`} className="text-sm text-semantic-error mt-1">{textError}</p>}
        </div>
        <div>
          <label htmlFor={`${id}-materials`} className="block text-sm font-medium text-ink mb-1">Which part (optional)</label>
          <input
            id={`${id}-materials`}
            type="text"
            value={draft.materials_specified}
            onChange={(e) => setDraft((d) => ({ ...d, materials_specified: e.target.value }))}
            aria-describedby={`${id}-materials-hint`}
            autoComplete="off"
            maxLength={500}
            className={fieldClass}
          />
          <p id={`${id}-materials-hint`} className="text-xs text-archive mt-1">
            In your words, for example Copy 2, v. 3 or Front pastedown. Shown with the note.
          </p>
        </div>
        <div className="flex items-start gap-2 sm:pt-6">
          <input
            id={`${id}-private`}
            type="checkbox"
            checked={draft.is_private}
            onChange={(e) => {
              setPrivacyChosen(true);
              setDraft((d) => ({ ...d, is_private: e.target.checked }));
            }}
            aria-describedby={`${id}-private-hint`}
            className="h-4 w-4 mt-1"
          />
          <div>
            <label htmlFor={`${id}-private`} className="text-sm text-ink">Staff only</label>
            <p id={`${id}-private-hint`} className="text-xs text-archive">
              Kept out of the public catalog, its search, and records sent to other catalogs.
            </p>
          </div>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Saving…' : submitText}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} aria-label={cancelLabel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}

interface Props {
  orgId: string;
  recordId: string;
  notes: BibCopyNote[];
  holdings: BibHolding[];
  canEdit: boolean;
}

/** "Provenance note 2" — names a note in buttons and announcements. */
function noteLabel(n: BibCopyNote, notes: BibCopyNote[]): string {
  const same = notes.filter((o) => o.note_type === n.note_type);
  const label = copyNoteTypeLabel(n.note_type);
  return same.length > 1 ? `${label} note ${same.indexOf(n) + 1}` : `${label} note`;
}

/**
 * Notes about the library's own copies: where each came from, who owned it,
 * its binding and markings, and work done on it. Staff-only notes never reach
 * the public catalog or records harvested from it. Shown inside a workspace
 * section, which gives it its heading.
 */
export function LibraryCopyNotes({ orgId, recordId, notes, holdings, canEdit }: Props) {
  const queryClient = useQueryClient();
  const topRef = useRef<HTMLDivElement>(null);
  const editRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [announcement, setAnnouncement] = useState('');
  const [error, setError] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [focusId, setFocusId] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState<BibCopyNote | null>(null);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['library-record', orgId, recordId] });

  useEffect(() => {
    if (focusId && editRefs.current[focusId]) {
      editRefs.current[focusId]?.focus();
      setFocusId(null);
    }
  }, [focusId, notes]);

  const add = async (input: BibCopyNoteInput) => {
    const created = await addBibCopyNote(orgId, recordId, input);
    await refresh();
    setAnnouncement(`Added a ${copyNoteTypeLabel(created.note_type).toLowerCase()} note${created.is_private ? ', staff only' : ''}.`);
  };

  const save = async (n: BibCopyNote, input: BibCopyNoteInput) => {
    await updateBibCopyNote(orgId, recordId, n.copy_note_id, input);
    await refresh();
    setAnnouncement(`Saved ${noteLabel(n, notes).toLowerCase()}.`);
    setEditingId(null);
    setFocusId(n.copy_note_id);
  };

  const remove = async (n: BibCopyNote) => {
    setError('');
    const label = noteLabel(n, notes);
    try {
      await deleteBibCopyNote(orgId, recordId, n.copy_note_id);
      await refresh();
      setAnnouncement(`Removed ${label.toLowerCase()}.`);
      if (editingId === n.copy_note_id) setEditingId(null);
      topRef.current?.focus();
    } catch (err) {
      setError(`Could not remove ${label.toLowerCase()}: ${(err as Error).message}`);
    }
  };

  const editing = notes.find((n) => n.copy_note_id === editingId) ?? null;

  return (
    <div ref={topRef} tabIndex={-1} role="group" aria-label="Notes about the library's copies" className="focus:outline-none">
      <p className="text-sm text-archive mb-3">
        Provenance, binding, markings, where a copy came from and work done on it. Former owners and binders can
        also be added as names, so readers can search for them.
      </p>
      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>
      {error && (
        <p role="alert" className="mb-3 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}

      {notes.length === 0 ? (
        <p className="text-sm text-archive">No notes about the library&apos;s copies yet.</p>
      ) : (
        <ul className="divide-y divide-lichen">
          {notes.map((n) => {
            const label = noteLabel(n, notes);
            return (
              <li key={n.copy_note_id} className="py-3 flex flex-wrap gap-3 justify-between">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-ink">
                    {copyNoteTypeLabel(n.note_type)}
                    {n.applies_to && <span className="font-normal text-archive">{` — ${n.applies_to}`}</span>}
                    {n.is_private && (
                      <span className="ml-2 inline-block rounded px-1.5 py-0.5 text-xs font-normal bg-stone text-ink">Staff only</span>
                    )}
                  </p>
                  <p className="text-sm text-ink whitespace-pre-line mt-1">{n.text}</p>
                </div>
                {canEdit && (
                  <div className="flex flex-wrap gap-2 items-start">
                    <button
                      type="button"
                      ref={(el) => { editRefs.current[n.copy_note_id] = el; }}
                      onClick={() => setEditingId(n.copy_note_id)}
                      aria-label={`Edit ${label.toLowerCase()}`}
                      className={`btn btn-tertiary min-h-[44px] ${focusRing}`}
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmRemove(n)}
                      aria-label={`Remove ${label.toLowerCase()}`}
                      className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}
                    >
                      Remove
                    </button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {canEdit && (editing ? (
        <NoteForm
          key={editing.copy_note_id}
          heading={`Edit ${noteLabel(editing, notes).toLowerCase()}`}
          holdings={holdings}
          initial={draftOf(editing)}
          submitText="Save note"
          onSave={(input) => save(editing, input)}
          onCancel={() => { setEditingId(null); setFocusId(editing.copy_note_id); }}
          cancelLabel={`Cancel editing ${noteLabel(editing, notes).toLowerCase()}`}
          focusOnMount
        />
      ) : (
        <AddArea label="Add a note about a copy">
          {({ close }) => (
            <NoteForm
              heading="Add a note about a copy"
              holdings={holdings}
              initial={emptyDraft()}
              submitText="Add note"
              onSave={async (input) => { await add(input); close(); }}
              onCancel={() => close()}
              cancelLabel="Cancel adding a note"
              isNew
            />
          )}
        </AddArea>
      ))}

      <ConfirmDialog
        isOpen={!!confirmRemove}
        onClose={() => setConfirmRemove(null)}
        onConfirm={() => { if (confirmRemove) void remove(confirmRemove); }}
        title={confirmRemove ? `Remove ${noteLabel(confirmRemove, notes).toLowerCase()}?` : 'Remove note?'}
        message={confirmRemove ? `“${confirmRemove.text.length > 120 ? `${confirmRemove.text.slice(0, 120)}…` : confirmRemove.text}” will be removed.` : ''}
        confirmText="Remove note"
        confirmStyle="danger"
      />
    </div>
  );
}
