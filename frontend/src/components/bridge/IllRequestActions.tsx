/**
 * IllRequestActions — what can be done to an interlibrary loan request now, by
 * the library (or both) that whoever is looking acts for.
 */
import { useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { doToIllRequest, type IllActionBody, type IllActionName, type IllRefusal, type IllRequest } from '../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { firstField, useFocusWhenLost } from '../../lib/focusWhenLost';
import { useMyIllLibraries } from '../../hooks/useMyIllLibraries';
import IllLenderList, { type LenderChoice } from './IllLenderList';
import { Labelled } from './illUi';
import { button, fieldClass, linkClass } from './illStyles';
import { todayHere } from './illForWhom';
import { ACTION_LABELS, ASKS_MORE, nextAction, REFUSALS, SIDE_ACTIONS } from './illRequestText';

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
  const [note, setNote] = useState('');
  const [reason, setReason] = useState<IllRefusal>('not_on_shelf');
  const [due, setDue] = useState(request.usual_due_on ?? '');
  const [barcode, setBarcode] = useState(request.item_barcode ?? '');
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
    onDo({
      note: note.trim() || null,
      ...(action === 'cannot' && { reason }),
      ...((action === 'ship' || action === 'renew') && { due_on: due || null }),
      ...(action === 'ship' && { item_barcode: barcode.trim() || null }),
    });
  };
  const askable = directory.filter((l) => l.lends && l.library_id !== request.borrower.library_id
    && !request.attempts.some((a) => a.library.library_id === l.library_id && (a.status === 'asked' || a.status === 'yes')));
  const again = new URLSearchParams({ title: request.title.split(':')[0], request: request.request_id });
  return (
    <form onSubmit={submit} noValidate aria-label={ACTION_LABELS[action]} className="border border-lichen rounded-lg p-4 mt-3 space-y-3">
      {action === 'lenders' && (
        <>
          <IllLenderList label="Libraries still to ask, in this order" chosen={lenders} onChange={setLenders} choices={askable}
            empty="None." />
          <p className="text-sm text-ink">
            Or <Link to={`/organizations/${orgId}/bridge/ill/search?${again}`} className={linkClass}>search for who has it</Link>.
          </p>
        </>
      )}
      {action === 'cannot' && (
        <Labelled label="Why not">
          {(ids) => (
            <select {...ids} value={reason} className={fieldClass} onChange={(e) => setReason(e.target.value as IllRefusal)}>
              {Object.entries(REFUSALS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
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
        <Labelled label={`${NOTE_LABELS[action]} (optional)`}>
          {(ids) => <textarea {...ids} rows={2} value={note} maxLength={2000} className={fieldClass} onChange={(e) => setNote(e.target.value)} />}
        </Labelled>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="submit" aria-disabled={saving || undefined} className={button.primary}>
          {saving ? 'Saving…' : action === 'lenders' ? 'Ask these' : ACTION_LABELS[action]}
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
  useFocusWhenLost(`${asking} ${request.status} ${request.updated_at}`, () => (asking
    ? firstField(areaRef.current?.querySelector('form')) ?? areaRef.current?.querySelector<HTMLElement>('form button')
    : areaRef.current));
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
  const groups = (['borrower', 'lender', 'either'] as const)
    .map((side) => ({ side, actions: SIDE_ACTIONS[side].filter((a) => request.may.includes(a)) }))
    .filter((g) => g.actions.length);
  // One someone was choosing may no longer be there to.
  const open = asking && request.may.includes(asking) ? asking : null;
  const names = { borrower: request.borrower.name, lender: request.lender?.name ?? '', either: 'Either library' };
  return (
    <div ref={areaRef} tabIndex={-1} aria-label="What you can do" role="group" className="outline-none">
      {error && <p role="alert" className="text-sm text-semantic-error mb-2">{error}</p>}
      {groups.map(({ side, actions }) => (
        <div key={side} className="mb-2">
          {both && <p className="text-xs text-archive mb-1">{names[side]}</p>}
          <div className="flex flex-wrap gap-2">
            {actions.map((a) => (
              <button key={a} type="button" aria-disabled={!!saving || undefined}
                aria-expanded={ASKS_MORE.has(a) ? open === a : undefined}
                className={a === next ? button.primary : side === 'either' || a === 'cancel' ? button.tertiary : button.secondary}
                onClick={() => {
                  if (ASKS_MORE.has(a)) setAsking(open === a ? null : a);
                  else void perform(a);
                }}>
                {saving === a ? 'Saving…' : ACTION_LABELS[a]}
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
