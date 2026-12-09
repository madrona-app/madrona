/**
 * IllPrintPage — print interlibrary loans: the list of what to find on the
 * shelves, straps to go round what is sent, and address labels.
 *
 * Route: /organizations/:orgId/bridge/ill/print   (?library)
 * Backend: routers/ill_print.py.
 */
import { useId, useState, type FormEvent } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Printer } from 'lucide-react';
import {
  getIllRequests, getIllSheets, illRequestKeys, printIll, type IllListQuery, type IllPrintKind,
} from '../../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { saveFile } from '../../../lib/saveFile';
import { formatNumber } from '@/lib/formatters';
import { useMyIllLibraries } from '../../../hooks/useMyIllLibraries';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { todayHere } from '../../../components/bridge/illForWhom';
import { Labelled, PageHeader, Tick } from '../../../components/bridge/illUi';
import { button, fieldClass, focusRing, linkClass } from '../../../components/bridge/illStyles';

const KINDS: Record<IllPrintKind, string> = {
  list: 'The list of what to find', straps: 'Straps, to go round each thing', labels: 'Address labels',
};
type Which = 'out' | 'back';
const WHICH: Record<Which, Pick<IllListQuery, 'side' | 'status'> & { label: string }> = {
  out: { label: 'To find and send', side: 'lending', status: ['asking', 'sending'] },
  back: { label: 'Here, or to send back', side: 'borrowing', status: ['received'] },
};
const MOST = 200;

export default function IllPrintPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const id = useId();
  const [params, setParams] = useSearchParams();
  const library = params.get('library') ?? '';
  const { everything, mayActFor } = useMyIllLibraries(orgId);
  const [kind, setKind] = useState<IllPrintKind>('list');
  const [chosenWhich, setWhich] = useState<Which>('out');
  // What is here to be lent isn't to be found.
  const which = kind === 'list' ? 'out' : chosenWhich;
  const [paper, setPaper] = useState<'letter' | 'a4'>('letter');
  const [sheet, setSheet] = useState('');
  const [startAt, setStartAt] = useState('1');
  const [reader, setReader] = useState(false);
  // Those not to print.
  const [off, setOff] = useState<ReadonlySet<string>>(new Set());
  const [making, setMaking] = useState(false);
  const [said, setSaid] = useState('');
  const [error, setError] = useState('');

  const { side, status } = WHICH[which];
  const query: IllListQuery = { side, status, library, limit: MOST };
  const { data, error: failed, isLoading } = useQuery({
    queryKey: illRequestKeys.list(orgId, query),
    queryFn: () => getIllRequests(orgId, query),
  });
  const { data: sheets } = useQuery({
    queryKey: illRequestKeys.sheets(orgId), queryFn: () => getIllSheets(orgId), enabled: kind === 'labels', staleTime: Infinity,
  });
  const onSheet = sheets?.items.find((s) => s.key === sheet) ?? sheets?.items[0];
  const rows = (data?.items ?? []).filter((r) => r.lender);
  const chosen = rows.filter((r) => !off.has(r.request_id));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (making) return;
    setSaid('');
    if (!chosen.length) {
      setError('Choose at least one request.');
      return;
    }
    const first = Number(startAt);
    if (kind === 'labels' && !(Number.isInteger(first) && first >= 1 && first <= (onSheet?.per_sheet ?? 1))) {
      setError(`Start at a label from 1 to ${onSheet?.per_sheet ?? 1}.`);
      return;
    }
    setError('');
    setMaking(true);
    try {
      const pdf = await printIll(orgId, {
        kind, requests: chosen.map((r) => r.request_id),
        ...(kind === 'labels' ? { sheet: onSheet?.key, start_at: first } : { paper }),
        ...(kind === 'straps' && which === 'back' && { reader }),
      });
      saveFile(pdf, `interlibrary-loan-${kind}-${todayHere()}.pdf`);
      setSaid('The PDF has been downloaded, ready to print.');
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    } finally {
      setMaking(false);
    }
  };

  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader icon={Printer} title="Print" intro="What to find on the shelves, and what goes with each thing sent." />
      <form onSubmit={(e) => void submit(e)} noValidate aria-label="Print" className="bg-parchment border border-lichen rounded-lg px-6 py-4 space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Labelled label="What to print">
            {(ids) => (
              <select {...ids} value={kind} className={fieldClass} onChange={(e) => setKind(e.target.value as IllPrintKind)}>
                {Object.entries(KINDS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            )}
          </Labelled>
          {kind !== 'list' && (
            <Labelled label="Of which requests">
              {(ids) => (
                <select {...ids} value={which} className={fieldClass} onChange={(e) => setWhich(e.target.value as Which)}>
                  {Object.entries(WHICH).map(([k, w]) => <option key={k} value={k}>{w.label}</option>)}
                </select>
              )}
            </Labelled>
          )}
          {mayActFor.length > 1 && (
            <Labelled label="Library">
              {(ids) => (
                <select {...ids} value={library} className={fieldClass}
                  onChange={(e) => setParams(e.target.value ? { library: e.target.value } : {})}>
                  <option value="">{everything ? 'Every library' : 'All of yours'}</option>
                  {mayActFor.map((l) => <option key={l.library_id} value={l.library_id}>{l.name}</option>)}
                </select>
              )}
            </Labelled>
          )}
          {kind === 'labels' ? (
            <>
              <Labelled label="Sheet of labels">
                {(ids) => (
                  <select {...ids} value={onSheet?.key ?? ''} className={fieldClass} onChange={(e) => setSheet(e.target.value)}>
                    {sheets?.items.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}
                  </select>
                )}
              </Labelled>
              <Labelled label="First label to print on" hint="For a sheet that’s been started: across, then down.">
                {(ids) => <input {...ids} inputMode="numeric" maxLength={3} value={startAt} className={fieldClass} onChange={(e) => setStartAt(e.target.value)} />}
              </Labelled>
            </>
          ) : (
            <Labelled label="Paper">
              {(ids) => (
                <select {...ids} value={paper} className={fieldClass} onChange={(e) => setPaper(e.target.value as 'letter' | 'a4')}>
                  <option value="letter">Letter</option>
                  <option value="a4">A4</option>
                </select>
              )}
            </Labelled>
          )}
        </div>
        {kind === 'straps' && which === 'back' && (
          <Tick label="Say which reader each is for" checked={reader} onChange={setReader}
            hint="For keeping on your shelf to be collected. Take it off before it goes back." />
        )}
        <fieldset>
          <legend className="text-sm font-medium text-ink mb-1">
            {WHICH[which].label}{data ? ` (${formatNumber(chosen.length)} of ${formatNumber(rows.length)} chosen)` : ''}
          </legend>
          {isLoading && <MadronaLoader />}
          {failed && <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(failed)}</p>}
          {data && rows.length === 0 && <p className="text-sm text-ink">None.</p>}
          {data && data.total > data.items.length && (
            <p className="text-sm text-ink mb-1">The newest {formatNumber(MOST)} of {formatNumber(data.total)} are here.</p>
          )}
          {rows.length > 1 && (
            <p className="flex gap-4 text-sm mb-1">
              <button type="button" className={linkClass} onClick={() => setOff(new Set())}>Choose all</button>
              <button type="button" className={linkClass} onClick={() => setOff(new Set(rows.map((r) => r.request_id)))}>Choose none</button>
            </p>
          )}
          <ul className="divide-y divide-lichen">
            {rows.map((r) => (
              <li key={r.request_id} className="flex items-start gap-2 py-2 text-sm">
                <input type="checkbox" id={`${id}-${r.request_id}`} checked={!off.has(r.request_id)} className={`h-4 w-4 mt-0.5 ${focusRing}`}
                  onChange={(e) => {
                    const next = new Set(off);
                    if (e.target.checked) next.delete(r.request_id);
                    else next.add(r.request_id);
                    setOff(next);
                  }} />
                <label htmlFor={`${id}-${r.request_id}`} className="flex-1 min-w-0 text-ink">
                  {r.title}
                  <span className="block text-xs text-archive">
                    {[`Request ${r.number}`, which === 'out' ? `for ${r.borrower.name}` : `from ${r.lender?.name}`, r.location, r.call_number].filter(Boolean).join(' · ')}
                  </span>
                </label>
                <Link to={`/organizations/${orgId}/bridge/ill/requests/${r.request_id}`} className={linkClass} aria-label={`See request ${r.number}`}>See it</Link>
              </li>
            ))}
          </ul>
        </fieldset>
        {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" aria-disabled={making || undefined} className={button.primary}>{making ? 'Making the PDF…' : 'Make the PDF'}</button>
          <p role="status" className="text-sm text-ink">{said}</p>
        </div>
      </form>
    </div>
  );
}
