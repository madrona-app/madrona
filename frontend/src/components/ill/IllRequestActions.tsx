/**
 * IllRequestActions — what can be done to an interlibrary loan request now, by
 * the library (or both) that whoever is looking acts for.
 */
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { doToIllRequest, type IllActionBody, type IllActionName, type IllRefusal, type IllRequest } from '../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { firstField, useFocusWhenLost } from '../../lib/focusWhenLost';
import { useMyIllLibraries } from '../../hooks/useMyIllLibraries';
import IllLenderList, { type LenderChoice } from './IllLenderList';
import { Labelled } from './illUi';
import { button, fieldClass, linkClass } from './illStyles';
import { todayHere } from './illForWhom';
import { actionLabel, ASKS_MORE, isTheirs, mayDo, nextAction, REFUSALS, SIDE_ACTIONS, THEIR_REFUSALS } from './illRequestText';

type Doing = Exclude<IllActionName, 'message'>;

const NOTE_LABELS: Partial<Record<Doing, string>> = {
  cancel: 'Note to the library being asked',
  ask_renewal: 'Note to the lending library',
  cannot: 'Note to the library that asked',
  ship: 'Note to the library borrowing it',
  renew: 'Note to the library borrowing it',
  refuse_renewal: 'Note to the library borrowing it',
  lost: 'What happened',
};

/** The rest of what doing something takes. */
function More({ orgId, request, action, saving, onDo, onCancel }: {
  orgId: string;
  request: IllRequest;
  action: Doing;
  saving: boolean;
  onDo: (body: IllActionBody) => void;
  onCancel: () => void;
}) {
  const formRef = useRef<HTMLFormElement>(null);
  // It is under the other buttons: whoever opened it needn't go past them.
  useEffect(() => {
    (firstField(formRef.current) ?? formRef.current?.querySelector('button'))?.focus();
  }, []);
  const [note, setNote] = useState('');
  const [reason, setReason] = useState<IllRefusal>('not_on_shelf');
  const [due, setDue] = useState(request.usual_due_on ?? '');
  const [barcode, setBarcode] = useState(request.item_barcode ?? '');
  const [number, setNumber] = useState(request.outside?.number ?? '');
  // Said for a library outside the group, rather than to it.
  const theirs = isTheirs(action, request.outside);
  const label = actionLabel(action, request.outside);
  const { directory } = useMyIllLibraries(orgId, action === 'lenders');
  const [lenders, setLenders] = useState<LenderChoice[]>(
    () => request.attempts.filter((a) => a.status === 'queued').map((a) => ({ ...a.library, call_number: a.call_number, location: a.location })),
  );
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (action === 'lenders') {
      onDo({ keep_order: true, lenders: lenders.map((l) => ({ library_id: l.library_id, call_number: l.call_number, location: l.location })) });
      return;
    }
    if (action === 'pass_on') {
      onDo({ outside_id: number.trim() || null });
      return;
    }
    onDo({
      note: note.trim() || null,
      ...(action === 'cannot' && { reason }),
      ...((action === 'ship' || action === 'renew') && { due_on: due || null }),
      ...(action === 'ship' && { item_barcode: barcode.trim() || null }),
    });
  };
  const askable = directory.filter((l) => l.lends && l.library_id !== request.borrower.library_id
    && !(l.outside && request.outside?.side === 'borrower')
    && !request.attempts.some((a) => a.library.library_id === l.library_id && (a.status === 'asked' || a.status === 'yes')));
  const again = new URLSearchParams({ title: request.title.split(':')[0], request: request.request_id });
  return (
    <form ref={formRef} onSubmit={submit} noValidate aria-label={label} className="border border-lichen rounded-lg p-4 mt-3 space-y-3">
      {action === 'lenders' && (
        <>
          <IllLenderList label="Libraries still to ask, in this order" chosen={lenders} onChange={setLenders} choices={askable}
            empty="None." />
          <p className="text-sm text-ink">
            Or <Link to={`/organizations/${orgId}/library/ill/search?${again}`} className={linkClass}>search for who has it</Link>.
          </p>
        </>
      )}
      {action === 'pass_on' && (
        <Labelled label="Its number there (optional)" hint="So that you can find it there.">
          {(ids) => <input {...ids} value={number} maxLength={255} className={fieldClass} autoComplete="off" onChange={(e) => setNumber(e.target.value)} />}
        </Labelled>
      )}
      {action === 'cannot' && (
        <Labelled label="Why not">
          {(ids) => (
            <select {...ids} value={reason} className={fieldClass} onChange={(e) => setReason(e.target.value as IllRefusal)}>
              {Object.entries(theirs ? THEIR_REFUSALS : REFUSALS).map(([k, why]) => (
                <option key={k} value={k}>{why.charAt(0).toUpperCase() + why.slice(1)}</option>
              ))}
            </select>
          )}
        </Labelled>
      )}
      {(action === 'ship' || action === 'renew') && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Labelled label="Due back">
            {(ids) => <input {...ids} type="date" min={todayHere()} value={due} className={fieldClass} onChange={(e) => setDue(e.target.value)} />}
          </Labelled>
          {action === 'ship' && (
            <Labelled label="Its barcode" hint="If you’d like to find the request by it.">
              {(ids) => <input {...ids} value={barcode} maxLength={80} className={fieldClass} autoComplete="off" onChange={(e) => setBarcode(e.target.value)} />}
            </Labelled>
          )}
        </div>
      )}
      {NOTE_LABELS[action] && (action !== 'cancel' || request.lender) && (
        <Labelled label={`${theirs ? 'What they said' : NOTE_LABELS[action]} (optional)`}>
          {(ids) => <textarea {...ids} rows={2} value={note} maxLength={2000} className={fieldClass} onChange={(e) => setNote(e.target.value)} />}
        </Labelled>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="submit" aria-disabled={saving || undefined} className={button.primary}>
          {saving ? 'Saving…' : action === 'pass_on' || (action === 'lenders' && request.status === 'review') ? 'Save'
            : action === 'lenders' ? 'Ask these' : label}
        </button>
        <button type="button" onClick={onCancel} className={button.tertiary}>{action === 'cancel' ? 'Keep it' : 'Back'}</button>
      </div>
    </form>
  );
}

export default function IllRequestActions({ orgId, request, onDone, onStale }: {
  orgId: string;
  request: IllRequest;
  onDone: (request: IllRequest) => void;
  /** It has changed since it was read. */
  onStale: () => void;
}) {
  const [asking, setAsking] = useState<Doing | null>(null);
  const [saving, setSaving] = useState<Doing | null>(null);
  const [error, setError] = useState('');
  const areaRef = useRef<HTMLDivElement>(null);
  // A button that has done its work goes, and so does a form.
  useFocusWhenLost(`${asking} ${request.status} ${request.updated_at}`, () => areaRef.current);
  const next = nextAction(request);

  const perform = async (action: Doing, body: IllActionBody = {}) => {
    if (saving) return;
    setSaving(action);
    setError('');
    try {
      const done = await doToIllRequest(orgId, request, action, body);
      setAsking(null);
      onDone(done);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
      if ((err as { status?: number }).status === 409) {
        setAsking(null);
        onStale();
      }
    } finally {
      setSaving(null);
    }
  };

  const both = request.sides.length === 2;
  const names = { borrower: request.borrower.name, lender: request.lender?.name ?? '', either: 'Either library' };
  const groups = (['borrower', 'lender', 'either'] as const).flatMap((side) => {
    const actions = SIDE_ACTIONS[side].filter((a) => mayDo(request, a));
    // What one outside the group does, and what is done for it.
    const theirs = actions.filter((a) => isTheirs(a, request.outside));
    return [
      { side, heading: both ? names[side] : '', actions: actions.filter((a) => !theirs.includes(a)) },
      { side, heading: `When you hear from ${names[side]}`, actions: theirs },
    ];
  }).filter((g) => g.actions.length);
  // One someone was choosing may no longer be there to.
  const open = asking && mayDo(request, asking) ? asking : null;
  return (
    <div ref={areaRef} tabIndex={-1} aria-label="What you can do" role="group" className="outline-none">
      {error && <p role="alert" className="text-sm text-semantic-error mb-2">{error}</p>}
      {groups.map(({ side, heading, actions }) => (
        <div key={`${side} ${heading}`} className="mb-2">
          {heading && <p className="text-xs text-archive mb-1">{heading}</p>}
          <div className="flex flex-wrap gap-2">
            {actions.map((a) => (
              <button key={a} type="button" aria-disabled={!!saving || undefined}
                aria-expanded={ASKS_MORE.has(a) ? open === a : undefined}
                className={a === next ? button.primary : side === 'either' || a === 'cancel' ? button.tertiary : button.secondary}
                onClick={() => {
                  if (ASKS_MORE.has(a)) setAsking(open === a ? null : a);
                  else void perform(a);
                }}>
                {saving === a ? 'Saving…' : actionLabel(a, request.outside)}
              </button>
            ))}
          </div>
        </div>
      ))}
      {open && (
        <More key={open} orgId={orgId} request={request} action={open} saving={!!saving}
          onDo={(body) => void perform(open, body)} onCancel={() => setAsking(null)} />
      )}
    </div>
  );
}
