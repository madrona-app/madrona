/**
 * IllScanPage — note one thing after another arriving, going and coming back,
 * by scanning the straps on them.
 *
 * Route: /organizations/:orgId/bridge/ill/scan     Takes ill.request.
 * Backend: routers/ill_requests.py.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { ScanLine } from 'lucide-react';
import {
  doToIllRequest, getIllRequests, illRequestKeys, type IllListSide, type IllRequest, type IllRequestRow,
} from '../../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { formatDayShort } from '@/lib/formatters';
import { usePermissions } from '../../../hooks/usePermissions';
import { Labelled, PageHeader } from '../../../components/bridge/illUi';
import { button, fieldClass, linkClass } from '../../../components/bridge/illStyles';
import { requestNumber } from '../../../components/bridge/illRequestText';

type Doing = 'receive' | 'return' | 'ship' | 'complete';

const DOING: Record<Doing, { label: string; side: IllListSide; done: (r: IllRequest) => string }> = {
  receive: {
    label: 'Things we borrowed have arrived', side: 'borrowing',
    done: (r) => `Arrived, due back ${r.due_on ? formatDayShort(r.due_on) : 'when they say'}.${r.patron_name ? ` For ${[r.patron_name, r.patron_phone, r.patron_email].filter(Boolean).join(', ')}.` : ''}`,
  },
  return: { label: 'We’re sending back what we borrowed', side: 'borrowing', done: (r) => `Going back to ${r.lender?.name}.` },
  ship: { label: 'We’re sending things we’re lending', side: 'lending', done: (r) => `Going to ${r.borrower.name}, due back ${r.due_on ? formatDayShort(r.due_on) : ''}.` },
  complete: { label: 'Things we lent have come back', side: 'lending', done: () => 'Back, and finished.' },
};

interface Scan {
  id: number;
  text: string;
  state: 'working' | 'done' | 'failed' | 'undone';
  said: string;
  request?: IllRequest | IllRequestRow;
}

/** The request on one of your libraries' lists with this number, or barcode. */
async function find(orgId: string, side: IllListSide, text: string): Promise<IllRequestRow> {
  const number = requestNumber(text);
  const { items } = await getIllRequests(orgId, { side, show: 'all', q: number === null ? text : String(number), limit: 50 });
  const byNumber = items.find((r) => r.number === number);
  if (byNumber) return byNumber;
  // A thing's own barcode may have been lent before.
  const open = items.filter((r) => !['done', 'cancelled', 'lost'].includes(r.status));
  if (open.length === 1) return open[0];
  throw new Error(open.length
    ? 'More than one request fits that. Use the number on the strap.'
    : `You aren’t ${side === 'borrowing' ? 'borrowing anything' : 'lending anything'} with that number.`);
}

export default function IllScanPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const id = useId();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const [doing, setDoing] = useState<Doing>('receive');
  const [text, setText] = useState('');
  const [scans, setScans] = useState<Scan[]>([]);
  const [said, setSaid] = useState('');
  const next = useRef(1);
  const fieldRef = useRef<HTMLInputElement>(null);

  const change = (scan: number, fields: Partial<Scan>) =>
    setScans((all) => all.map((s) => (s.id === scan ? { ...s, ...fields } : s)));
  const fresh = () => {
    void queryClient.invalidateQueries({ queryKey: illRequestKeys.all(orgId) });
  };
  // The next can be scanned while the last is being seen to.
  const scan = async (e: FormEvent) => {
    e.preventDefault();
    const scanned = text.trim();
    fieldRef.current?.focus();
    if (!scanned) return;
    const { side, done } = DOING[doing];
    const number = next.current++;
    setText('');
    setScans((all) => [{ id: number, text: scanned, state: 'working', said: '' }, ...all]);
    let request: IllRequestRow | undefined;
    try {
      request = await find(orgId, side, scanned);
      const now = await doToIllRequest(orgId, request, doing);
      change(number, { state: 'done', said: done(now), request: now });
      setSaid(`${now.title}: ${done(now)}`);
      fresh();
    } catch (err) {
      const why = err instanceof Error && !('status' in err) ? err.message : getFriendlyErrorMessage(err);
      change(number, { state: 'failed', said: why, request });
      setSaid(`${request?.title ?? scanned}: ${why}`);
    }
  };
  const undo = async (s: Scan) => {
    if (!s.request) return;
    try {
      await doToIllRequest(orgId, s.request, 'undo');
      change(s.id, { state: 'undone', said: 'Undone.' });
      setSaid(`${s.request.title}: undone.`);
      fresh();
    } catch (err) {
      change(s.id, { state: 'failed', said: getFriendlyErrorMessage(err) });
    }
    fieldRef.current?.focus();
  };

  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader icon={ScanLine} title="Scan in and out" intro="Note things arriving and going by scanning their straps, one after another." />
      {!hasPermission('ill.request')
        ? <p className="text-sm text-ink">Your role lets you see requests, but not change them.</p>
        : (
          <div className="bg-parchment border border-lichen rounded-lg px-6 py-4">
            <form onSubmit={(e) => void scan(e)} aria-label="Scan" className="max-w-2xl space-y-3 mb-4">
              <Labelled label="What’s happening">
                {(ids) => (
                  <select {...ids} value={doing} className={fieldClass}
                    onChange={(e) => { setDoing(e.target.value as Doing); fieldRef.current?.focus(); }}>
                    {Object.entries(DOING).map(([k, d]) => <option key={k} value={k}>{d.label}</option>)}
                  </select>
                )}
              </Labelled>
              <div>
                <label htmlFor={`${id}-scan`} className="block text-sm font-medium text-ink mb-1">Number on the strap, or its barcode</label>
                <div className="flex gap-2">
                  <input ref={fieldRef} id={`${id}-scan`} value={text} maxLength={80} autoComplete="off" className={fieldClass}
                    onChange={(e) => setText(e.target.value)} />
                  <button type="submit" className={button.primary}>Enter</button>
                </div>
              </div>
            </form>
            <p role="status" className="sr-only">{said}</p>
            {scans.length > 0 && (
              <>
                <h2 className="text-lg font-medium text-ink mb-1">Scanned</h2>
                <ul className="divide-y divide-lichen">
                  {scans.map((s) => (
                    <li key={s.id} className="flex flex-wrap items-start justify-between gap-3 py-2 text-sm">
                      <div className="min-w-0">
                        {s.request
                          ? <Link to={`/organizations/${orgId}/bridge/ill/requests/${s.request.request_id}`} className={linkClass}>{s.request.title}</Link>
                          : <span className="text-ink">{s.text}</span>}
                        {s.request && <span className="text-archive"> · {s.request.number}</span>}
                        <p className={s.state === 'failed' ? 'text-semantic-error' : 'text-ink'}>{s.state === 'working' ? 'Looking…' : s.said}</p>
                      </div>
                      {s.state === 'done' && (
                        <button type="button" className={button.tertiary} aria-label={`Undo ${s.request?.title}`} onClick={() => void undo(s)}>Undo</button>
                      )}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
    </div>
  );
}
