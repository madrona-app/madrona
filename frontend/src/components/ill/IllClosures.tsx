/** IllClosures — the days a library, or every library, is closed. */
import { useRef, useState, type FormEvent } from 'react';
import { addIllClosure, removeIllClosure, type IllClosure } from '../../lib/api/ill';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { firstField, useFocusWhenLost } from '../../lib/focusWhenLost';
import { formatDayShort } from '@/lib/formatters';
import { Labelled, Section } from './illUi';
import { button, fieldClass, linkClass } from './illStyles';

const days = (c: IllClosure) =>
  c.starts_on === c.ends_on ? formatDayShort(c.starts_on) : `${formatDayShort(c.starts_on)} to ${formatDayShort(c.ends_on)}`;

export default function IllClosures({ orgId, libraryId, title, intro, closures, canEdit, onChanged }: {
  orgId: string;
  /** Whose; null, every library's. */
  libraryId: string | null;
  title: string;
  intro?: string;
  closures: IllClosure[];
  canEdit: boolean;
  onChanged: () => Promise<unknown>;
}) {
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState({ starts_on: '', ends_on: '', reason: '' });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const formRef = useRef<HTMLFormElement>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  useFocusWhenLost(`${adding} ${closures.length}`, () => (adding ? firstField(formRef.current) : addRef.current));

  const change = async (what: () => Promise<unknown>, said: string) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await what();
      await onChanged();
      setAdding(false);
      setStatus(said);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    }
    setBusy(false);
  };
  const add = (e: FormEvent) => {
    e.preventDefault();
    if (!draft.starts_on) {
      setError('Give the first day.');
      return;
    }
    void change(() => addIllClosure(orgId, libraryId, {
      starts_on: draft.starts_on, ends_on: draft.ends_on || null, reason: draft.reason.trim() || null,
    }), 'Added');
  };

  return (
    <Section title={title} intro={intro} action={canEdit && !adding && (
      <button ref={addRef} type="button" className={button.secondary}
        onClick={() => { setDraft({ starts_on: '', ends_on: '', reason: '' }); setError(''); setStatus(''); setAdding(true); }}>
        Add days
      </button>
    )}>
      <p role="status" className="sr-only">{status}</p>
      {error && <p role="alert" className="text-sm text-semantic-error mb-2">{error}</p>}
      {adding && (
        <form ref={formRef} onSubmit={add} noValidate aria-label="Closed days" className="border border-lichen rounded-lg p-4 mb-3 space-y-3">
          <div className="grid gap-3 sm:grid-cols-[1fr_1fr_2fr]">
            <Labelled label="First day">
              {(ids) => <input {...ids} type="date" value={draft.starts_on} className={fieldClass} onChange={(e) => setDraft({ ...draft, starts_on: e.target.value })} />}
            </Labelled>
            <Labelled label="Last day" hint="If more than one.">
              {(ids) => <input {...ids} type="date" value={draft.ends_on} min={draft.starts_on || undefined} className={fieldClass} onChange={(e) => setDraft({ ...draft, ends_on: e.target.value })} />}
            </Labelled>
            <Labelled label="Why (optional)">
              {(ids) => <input {...ids} value={draft.reason} maxLength={200} className={fieldClass} onChange={(e) => setDraft({ ...draft, reason: e.target.value })} />}
            </Labelled>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="submit" aria-disabled={busy || undefined} className={button.primary}>{busy ? 'Saving…' : 'Save'}</button>
            <button type="button" onClick={() => { setAdding(false); setError(''); }} className={button.tertiary}>Cancel</button>
          </div>
        </form>
      )}
      {closures.length === 0 && !adding && <p className="text-sm text-ink">None to come.</p>}
      {closures.length > 0 && (
        <ul className="divide-y divide-lichen">
          {closures.map((c) => (
            <li key={c.closure_id} className="py-2 flex flex-wrap items-center justify-between gap-3 text-sm text-ink">
              <span>
                {days(c)}{c.reason && `: ${c.reason}`}
                {libraryId && !c.library_id && <span className="text-archive"> (every library)</span>}
              </span>
              {canEdit && (!libraryId || c.library_id) && (
                <button type="button" className={linkClass} aria-label={`Remove ${days(c)}`}
                  onClick={() => void change(() => removeIllClosure(orgId, c.closure_id), 'Removed')}>
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}
