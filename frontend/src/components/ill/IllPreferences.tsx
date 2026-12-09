/**
 * IllPreferences — the libraries a library would rather borrow from, in
 * order, and those it doesn't ask.
 */
import { useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getIllPreferences, illRequestKeys, setIllPreferences, type IllPreferences as Preferences } from '../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { useFocusWhenLost } from '../../lib/focusWhenLost';
import { useMyIllLibraries } from '../../hooks/useMyIllLibraries';
import IllLenderList, { type LenderChoice } from './IllLenderList';
import { Section } from './illUi';
import { button } from './illStyles';

function Editor({ orgId, libraryId, preferences, onSaved, onCancel }: {
  orgId: string;
  libraryId: string;
  preferences: Preferences;
  onSaved: (p: Preferences) => void;
  onCancel: () => void;
}) {
  const { directory } = useMyIllLibraries(orgId);
  const [preferred, setPreferred] = useState<LenderChoice[]>(preferences.preferred);
  const [blocked, setBlocked] = useState<LenderChoice[]>(preferences.blocked);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const taken = new Set([...preferred, ...blocked].map((l) => l.library_id));
  const choices = directory.filter((l) => l.library_id !== libraryId && !taken.has(l.library_id));
  const save = async () => {
    if (saving) return;
    setSaving(true);
    setError('');
    try {
      onSaved(await setIllPreferences(orgId, libraryId, preferred.map((l) => l.library_id), blocked.map((l) => l.library_id)));
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
      setSaving(false);
    }
  };
  return (
    <div className="space-y-4">
      <IllLenderList label="Asked first, in this order" chosen={preferred} onChange={setPreferred} choices={choices} empty="None."
        addLabel="Add a library to ask first" />
      <IllLenderList label="Never asked" chosen={blocked} onChange={setBlocked} choices={choices} empty="None."
        addLabel="Add a library not to ask" ordered={false} />
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <button type="button" aria-disabled={saving || undefined} className={button.primary} onClick={() => void save()}>{saving ? 'Saving…' : 'Save'}</button>
        <button type="button" className={button.tertiary} onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

export default function IllPreferences({ orgId, libraryId }: { orgId: string; libraryId: string }) {
  const queryClient = useQueryClient();
  const key = illRequestKeys.preferences(orgId, libraryId);
  // A library that isn't one's own doesn't say.
  const { data } = useQuery({ queryKey: key, queryFn: () => getIllPreferences(orgId, libraryId), retry: false });
  const [changing, setChanging] = useState(false);
  const [status, setStatus] = useState('');
  const changeRef = useRef<HTMLButtonElement>(null);
  const areaRef = useRef<HTMLDivElement>(null);
  useFocusWhenLost(changing, () => (changing ? areaRef.current?.querySelector<HTMLElement>('select, button') : changeRef.current));
  if (!data) return null;
  const names = (list: Preferences['preferred']) => list.map((l) => l.name).join(', ') || 'None';
  return (
    <Section title="Whom it borrows from" intro="Used to put libraries in order each time it asks for something."
      action={data.may_edit && !changing && (
        <button ref={changeRef} type="button" aria-label="Change whom it borrows from" className={button.secondary}
          onClick={() => { setStatus(''); setChanging(true); }}>Change</button>
      )}>
      <p role="status" className="sr-only">{status}</p>
      <div ref={areaRef}>
        {changing ? (
          <Editor orgId={orgId} libraryId={libraryId} preferences={data} onCancel={() => setChanging(false)}
            onSaved={(saved) => { queryClient.setQueryData(key, saved); setChanging(false); setStatus('Saved'); }} />
        ) : (
          <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[10rem_1fr]">
            <dt className="text-archive">Asked first</dt><dd className="text-ink">{names(data.preferred)}</dd>
            <dt className="text-archive">Never asked</dt><dd className="text-ink">{names(data.blocked)}</dd>
          </dl>
        )}
      </div>
    </Section>
  );
}
