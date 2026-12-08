/**
 * IllOutside — how a request to or from a library outside the group is getting
 * on where that library is, and what its system couldn't be told.
 * Backend: services/ill_outside.py, routers/ill_systems.py.
 */
import { useRef, useState } from 'react';
import { tellIllSystem, type IllOutside as Outside, type IllRequest } from '../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { useFocusWhenLost } from '../../lib/focusWhenLost';
import { Section } from './illUi';
import { button } from './illStyles';
import { ILL_SYSTEM_KINDS } from './illSystems';
import { inSentence, outsideStatus, told } from './illRequestText';

/** How the library hears of it. */
function words(o: Outside, asking: boolean): string {
  const system = `${o.system}${o.how === 'illiad' ? ` (${ILL_SYSTEM_KINDS.illiad.label})` : ''}`;
  if (o.side === 'lender') {
    switch (o.how) {
      case 'iso18626': return `It’s asked through ${system}, and what it says is shown here.`;
      case 'illiad': return `It’s asked through ${system}, and how that’s getting on is shown here. Say what happens, as you hear it.`;
      case 'openurl': return asking && !o.status
        ? 'Ask for it on the form below, then say here that you have.'
        : 'Say here what happens, as you hear it.';
      default: return asking && !o.status
        ? 'Ask it in the way you usually would, then say here that you have.'
        : 'Say here what happens, as you hear it.';
    }
  }
  return o.how === 'iso18626'
    ? `It’s told what happens through ${system}.`
    : 'Tell it what happens in the way you usually would, and say here what it does.';
}

export default function IllOutside({ orgId, request, outside: o, canAct, onDone }: {
  orgId: string;
  request: IllRequest;
  outside: Outside;
  canAct: boolean;
  onDone: (request: IllRequest, words: string) => void;
}) {
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const areaRef = useRef<HTMLDivElement>(null);
  // A button goes with what it was for.
  useFocusWhenLost(o.unsent.map((u) => u.message_id).join(), () => areaRef.current);

  const tell = async (messageId: string, what: 'again' | 'drop') => {
    if (busy) return;
    setBusy(`${messageId} ${what}`);
    setError('');
    try {
      const done = await tellIllSystem(orgId, request.request_id, messageId, what);
      const still = done.outside?.unsent.find((u) => u.message_id === messageId);
      onDone(done, still ? `${o.library} still couldn’t be told` : what === 'again' ? `${o.library} has been told` : 'Taken off the list');
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    } finally {
      setBusy('');
    }
  };

  return (
    <Section title={`${o.library} is outside the group`}>
      <div ref={areaRef} tabIndex={-1} className="outline-none text-sm text-ink">
        <p>{words(o, request.status === 'asking')}</p>
        {(o.number || o.status) && (
          <dl className="grid gap-x-6 gap-y-1 mt-2 sm:grid-cols-[10rem_1fr]">
            {o.status && (<><dt className="text-archive">How it is there</dt><dd>{outsideStatus(o.status)}</dd></>)}
            {o.number && (<><dt className="text-archive">Its number there</dt><dd className="break-words">{o.number}</dd></>)}
          </dl>
        )}
        {o.link && (
          <p className="mt-3">
            <a href={o.link} target="_blank" rel="noreferrer" className={button.secondary}>
              Open the form at {o.system}<span className="sr-only"> (opens in a new tab)</span>
            </a>
          </p>
        )}
        {error && <p role="alert" className="mt-2 text-semantic-error">{error}</p>}
        {o.unsent.length > 0 && (
          <ul className="mt-3 space-y-3">
            {o.unsent.map((u) => (
              <li key={u.message_id} className="border-l-2 border-semantic-error/40 pl-3">
                <p>
                  {o.library} {u.failed ? 'couldn’t be' : 'hasn’t yet been'} told {told(u.what)}{u.why && `: ${inSentence(u.why)}`}.
                  {!u.failed && ' It’ll be tried again within the hour.'}
                </p>
                {canAct && (
                  <div className="flex flex-wrap gap-2 mt-2">
                    <button type="button" aria-disabled={!!busy || undefined} className={button.secondary} onClick={() => void tell(u.message_id, 'again')}>
                      {busy === `${u.message_id} again` ? 'Trying…' : 'Try again now'}
                    </button>
                    <button type="button" aria-disabled={!!busy || undefined} className={button.tertiary} onClick={() => void tell(u.message_id, 'drop')}>
                      {busy === `${u.message_id} drop` ? 'Saving…' : 'We’ve told them'}
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Section>
  );
}
