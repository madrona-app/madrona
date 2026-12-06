/**
 * NoticeWording — in Library settings: the library's own words for each
 * kind of notice (ready to collect, due soon, each overdue notice, lost):
 * its subject, opening and closing, with a preview of the notice as it
 * would go. Emails and printed letters both use them. The greeting, the
 * copies, their days and the account link stay as Madrona writes them.
 * Seeing takes library.view; wording, permission to manage the library's
 * settings. Backend: routers/library_notice_texts.py.
 */
import { useId, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  getLibraryNoticeTexts,
  libraryNoticeTextsQueryKey,
  previewLibraryNoticeText,
  saveLibraryNoticeText,
  type LibraryNoticeText,
  type LibraryNoticeWords,
} from '../../lib/api/library';
import { getFriendlyErrorMessage } from '../../lib/apiClient';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

const keyOf = (t: Pick<LibraryNoticeText, 'kind' | 'stage'>) => `${t.kind}:${t.stage}`;

function Editor({ orgId, notice, canManage }: { orgId: string; notice: LibraryNoticeText; canManage: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<LibraryNoticeWords>({
    subject: notice.subject, opening: notice.opening, closing: notice.closing,
  });
  const [failure, setFailure] = useState('');
  const [status, setStatus] = useState('');
  const [preview, setPreview] = useState<{ subject: string; text: string } | null>(null);
  const changed = draft.subject !== notice.subject || draft.opening !== notice.opening || draft.closing !== notice.closing;

  const save = useMutation({
    mutationFn: (words: LibraryNoticeWords | null) => saveLibraryNoticeText(
      orgId, notice.kind, notice.stage, words ?? { subject: null, opening: null, closing: null },
    ),
    onSuccess: (next) => {
      setFailure('');
      setDraft({ subject: next.subject, opening: next.opening, closing: next.closing });
      setStatus(next.own ? `Saved. ${next.label} notices are in the library's words.` : `Saved. ${next.label} notices are in the standard words.`);
      void queryClient.invalidateQueries({ queryKey: libraryNoticeTextsQueryKey(orgId) });
    },
    onError: (err) => {
      setStatus('');
      setFailure(getFriendlyErrorMessage(err));
    },
  });
  const show = useMutation({
    mutationFn: () => previewLibraryNoticeText(orgId, notice.kind, notice.stage, draft),
    onSuccess: (got) => { setFailure(''); setPreview({ subject: got.subject, text: got.text }); },
    onError: (err) => { setPreview(null); setFailure(getFriendlyErrorMessage(err)); },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (save.isPending) return;
    setStatus('');
    if (!draft.subject.trim()) {
      setFailure('Give the subject, or use the standard words.');
      return;
    }
    save.mutate(draft);
  };

  const field = (name: keyof LibraryNoticeWords, label: string, hint: string, rows?: number) => (
    <div>
      <label htmlFor={`${id}-${name}`} className="block text-sm font-medium text-ink mb-1">{label}</label>
      {rows ? (
        <textarea id={`${id}-${name}`} rows={rows} value={draft[name]} maxLength={2000} readOnly={!canManage}
          aria-describedby={`${id}-${name}-hint`} className={fieldClass}
          onChange={(e) => { setDraft({ ...draft, [name]: e.target.value }); setStatus(''); }} />
      ) : (
        <input id={`${id}-${name}`} value={draft[name]} maxLength={200} readOnly={!canManage}
          aria-describedby={`${id}-${name}-hint`} className={fieldClass}
          onChange={(e) => { setDraft({ ...draft, [name]: e.target.value }); setStatus(''); }} />
      )}
      <p id={`${id}-${name}-hint`} className="text-xs text-archive mt-1">{hint}</p>
    </div>
  );

  return (
    <form onSubmit={submit} noValidate aria-label={`Words of the ${notice.label.toLowerCase()} notice`} className="space-y-4">
      {field('subject', 'Subject', '{library} is the library’s name. One line; it never names the patron.')}
      {field('opening', 'Opening', 'Before the list of copies. {name} is the patron’s name. Empty: none.', 3)}
      {field('closing', 'Closing', 'After the list and the link to their account, before the footer. Empty: none.', 3)}
      {failure && <p role="alert" className="text-sm text-semantic-error">{failure}</p>}
      {canManage ? (
        <div className="flex flex-wrap gap-2">
          <button type="submit" aria-disabled={save.isPending || undefined} className={`btn-primary text-sm min-h-[44px] ${focusRing}`}>
            {save.isPending ? 'Saving…' : 'Save words'}
          </button>
          <button type="button" onClick={() => show.mutate()} aria-disabled={show.isPending || undefined}
            className={`btn btn-secondary text-sm min-h-[44px] ${focusRing}`}>
            {show.isPending ? 'Making the preview…' : 'Preview'}
          </button>
          {(notice.own || changed) && (
            <button type="button" onClick={() => { setStatus(''); save.mutate(null); }}
              className={`btn btn-tertiary text-sm min-h-[44px] ${focusRing}`}>
              Use the standard words
            </button>
          )}
        </div>
      ) : (
        <p className="text-sm text-accessible-gray">Changing these requires permission to manage the library's settings.</p>
      )}
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">{status}</div>
      {preview && (
        <section aria-labelledby={`${id}-preview`} className="border border-lichen rounded-lg p-4 bg-stone/30">
          <h4 id={`${id}-preview`} className="text-sm font-medium text-ink">Preview, to a made-up patron about made-up copies</h4>
          <p className="text-sm text-ink mt-2"><span className="font-medium">Subject:</span> {preview.subject}</p>
          <pre className="mt-2 text-sm text-ink whitespace-pre-wrap font-sans">{preview.text}</pre>
        </section>
      )}
    </form>
  );
}

export default function NoticeWording({ orgId, canManage }: { orgId: string; canManage: boolean }) {
  const id = useId();
  const { data, isLoading, error } = useQuery({
    queryKey: libraryNoticeTextsQueryKey(orgId),
    queryFn: () => getLibraryNoticeTexts(orgId),
  });
  const [chosen, setChosen] = useState('hold_ready:0');
  if (isLoading) return <p className="text-sm text-archive">Loading the notices’ words…</p>;
  if (error) return <p role="alert" className="text-sm text-semantic-error">Could not load the notices’ words: {getFriendlyErrorMessage(error)}</p>;
  const items = data?.items ?? [];
  const notice = items.find((t) => keyOf(t) === chosen) ?? items[0];
  if (!notice) return null;
  return (
    <div className="space-y-4">
      <h3 className="text-base font-semibold text-ink">Words</h3>
      <p className="text-sm text-archive">
        Each notice greets the patron by name, then says your opening, lists the copies with their days, links to
        their library account, then says your closing and the footer. Emails and printed letters say the same.
      </p>
      <div className="max-w-sm">
        <label htmlFor={`${id}-which`} className="block text-sm font-medium text-ink mb-1">Notice</label>
        <select id={`${id}-which`} value={keyOf(notice)} onChange={(e) => setChosen(e.target.value)} className={fieldClass}>
          {items.map((t) => (
            <option key={keyOf(t)} value={keyOf(t)}>{t.label}{t.own ? ' (your words)' : ''}</option>
          ))}
        </select>
      </div>
      <Editor key={keyOf(notice)} orgId={orgId} notice={notice} canManage={canManage} />
    </div>
  );
}
