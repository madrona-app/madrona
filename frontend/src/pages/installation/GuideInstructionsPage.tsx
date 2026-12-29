import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Sparkles } from 'lucide-react';
import { apiFetch } from '../../lib/apiClient';
import { formatDateTime } from '@/lib/formatters';
import ConfirmDialog from '../../components/ConfirmDialog';
import { useToast } from '../../contexts/ToastContext';
import { Badge, Loaded, Page, Panel } from '../../components/installation/parts';
import { message } from '../../components/installation/text';
import { GUIDE_TABS } from './tabs';

interface Prompt {
  prompt_id: string;
  persona: string;
  content: string;
  updated_at: string;
}

const PATH = '/admin/system-prompts';
const KEY = ['installation', 'guide-instructions'];

const PERSONAS = [
  { key: 'staff', title: 'For staff', intro: 'How Guide answers people working in Madrona.' },
  { key: 'visitor', title: 'For visitors', intro: "How it answers the public on an organization's site and in its galleries." },
  { key: 'guide', title: 'For Guide on its own', intro: 'How it answers people who have Guide without the other apps.' },
];

function Instructions({ persona, title, intro, prompt }: { persona: string; title: string; intro: string; prompt?: Prompt }) {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const [draft, setDraft] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const refresh = () => queryClient.invalidateQueries({ queryKey: KEY });

  const save = useMutation({
    mutationFn: (content: string) =>
      prompt
        ? apiFetch(`${PATH}/${prompt.prompt_id}`, { method: 'PUT', body: JSON.stringify({ content }) })
        : apiFetch(PATH, { method: 'POST', body: JSON.stringify({ persona, content }) }),
    onSuccess: async () => {
      await refresh();
      setDraft(null);
      showToast({ type: 'success', title: 'Saved', message: 'Guide follows it within a minute.' });
    },
  });
  const revert = useMutation({
    mutationFn: () => apiFetch(`${PATH}/${prompt?.prompt_id}`, { method: 'DELETE' }),
    onSuccess: refresh,
  });
  const error = save.error ?? revert.error;

  return (
    <Panel title={title} intro={intro} action={<Badge tone={prompt ? 'info' : 'plain'}>{prompt ? 'Yours' : "Madrona's own"}</Badge>}>
      {error && <p role="alert" className="mb-3 text-sm text-semantic-error">{message(error, 'That did not work.')}</p>}
      {draft !== null ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate(draft);
          }}
        >
          <label className="flex flex-col gap-1 text-sm text-ink">
            {title}: instructions
            <textarea required rows={16} className="input font-mono text-sm leading-relaxed" value={draft} onChange={(e) => setDraft(e.target.value)} />
          </label>
          {!prompt && <p className="mt-1 text-xs text-archive">These take the place of Madrona&apos;s own, which are not added to them.</p>}
          <div className="mt-3 flex gap-2">
            <button type="submit" className="btn-primary" disabled={save.isPending || !draft.trim()}>{save.isPending ? 'Saving…' : 'Save'}</button>
            <button type="button" className="btn-tertiary" onClick={() => { setDraft(null); save.reset(); }}>Cancel</button>
          </div>
        </form>
      ) : (
        <>
          {prompt && (
            <>
              <pre className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words rounded-institutional border border-lichen bg-stone/30 p-3 font-mono text-sm leading-relaxed text-ink">
                {prompt.content}
              </pre>
              <p className="mt-1 text-xs text-archive">Changed {formatDateTime(prompt.updated_at)}</p>
            </>
          )}
          <div className="mt-3 flex gap-2">
            <button type="button" className="btn-secondary" aria-label={`${prompt ? 'Change' : 'Write your own'}: ${title}`} onClick={() => setDraft(prompt?.content ?? '')}>
              {prompt ? 'Change' : 'Write your own'}
            </button>
            {prompt && (
              <button type="button" className="btn-tertiary" disabled={revert.isPending} aria-label={`Go back to Madrona's own: ${title}`} onClick={() => setAsking(true)}>
                Go back to Madrona&apos;s own
              </button>
            )}
          </div>
        </>
      )}
      <ConfirmDialog
        isOpen={asking}
        onClose={() => setAsking(false)}
        onConfirm={() => revert.mutate()}
        title="Go back to Madrona's own?"
        message="Yours are deleted. Copy them first if you may want them again."
        confirmText="Go back"
        confirmStyle="danger"
      />
    </Panel>
  );
}

export default function GuideInstructionsPage() {
  const prompts = useQuery({
    queryKey: KEY,
    queryFn: ({ signal }) => apiFetch<{ prompts: Prompt[] }>(PATH, { signal }),
  });
  return (
    <Page
      icon={Sparkles}
      title="Guide"
      intro="What Guide is told before every conversation, in every organization. Who is asking and the record they have open are always added."
      tabs={GUIDE_TABS}
    >
      <Loaded query={prompts} failed="The instructions could not be loaded.">
        {({ prompts: all }) => (
          <div className="max-w-4xl space-y-4">
            {PERSONAS.map(({ key, title, intro }) => (
              <Instructions key={key} persona={key} title={title} intro={intro} prompt={all.find((p) => p.persona === key)} />
            ))}
          </div>
        )}
      </Loaded>
    </Page>
  );
}
