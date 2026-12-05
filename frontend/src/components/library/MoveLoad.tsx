/**
 * MoveLoad — one step of moving a library here: copies, the loans still
 * open, or past loans, loaded from the old system's CSV file
 * (LibraryMovePage).
 *
 * The whole file is previewed at once: what loading it would do, counts to
 * set beside the old system's own, and every line that is wrong. It then
 * loads in parts of LOAD_PART_ROWS rows (past loans HISTORY_PART_ROWS), one after another; a part loaded
 * again leaves what is here already as it is, so a load cut short finishes
 * by loading the file again.
 * Backend: routers/library_loads.py, services/library_copy_load.py,
 * services/library_loan_load.py, services/library_history_load.py.
 */
import { useId, useRef, useState } from 'react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  HISTORY_PART_ROWS,
  LOAD_PART_ROWS,
  previewCopyLoad,
  previewHistoryLoad,
  previewLoanLoad,
  runCopyLoad,
  runHistoryLoad,
  runLoanLoad,
  type LibraryCopyLoad,
  type LibraryHistoryLoad,
  type LibraryLoanLoad,
} from '../../lib/api/library';
import { formatDateTime, formatNumber } from '@/lib/formatters';
import { csvParts } from './csvParts';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;
const th = 'px-3 py-2 text-left font-medium text-ink';
const td = 'px-3 py-2 text-ink';

type Kind = 'copies' | 'loans' | 'history';
type Preview = LibraryCopyLoad | LibraryLoanLoad | LibraryHistoryLoad;
interface Totals { create: number; skip: number; holdings: number; unknown: number }
interface Counted { create: number; skip: number; new_holdings?: number; unknown?: number }

const NOUNS: Record<Kind, readonly [string, string]> = {
  copies: ['copy', 'copies'], loans: ['loan', 'loans'], history: ['past loan', 'past loans'],
};
const HINTS: Record<Kind, string> = {
  copies: 'Up to 150,000 copies and 30 MB',
  loans: 'Up to 50,000 loans and 10 MB',
  history: 'Up to 200,000 past loans and 20 MB',
};

function previewFile(kind: Kind, orgId: string, file: File): Promise<Preview> {
  if (kind === 'copies') return previewCopyLoad(orgId, file);
  return kind === 'loans' ? previewLoanLoad(orgId, file) : previewHistoryLoad(orgId, file);
}

function loadFile(kind: Kind, orgId: string, file: File): Promise<Preview> {
  if (kind === 'copies') return runCopyLoad(orgId, file);
  return kind === 'loans' ? runLoanLoad(orgId, file) : runHistoryLoad(orgId, file);
}

function readText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ''));
    reader.onerror = () => reject(new Error('The file could not be read.'));
    reader.readAsText(file);
  });
}

function summary(kind: Kind, p: Counted, done = false): string {
  const parts = kind === 'copies'
    ? [
      p.create > 0 && `${plural(p.create, 'copy', 'copies')} ${done ? 'added' : 'to add'}${p.new_holdings
        ? ` (with ${plural(p.new_holdings, 'new holding', 'new holdings')})` : ''}`,
      p.skip > 0 && `${formatNumber(p.skip)} with a barcode a copy here has already, left as they are`,
    ]
    : kind === 'loans'
      ? [
        p.create > 0 && `${plural(p.create, 'loan', 'loans')} ${done ? 'made' : 'to make'}`,
        p.skip > 0 && `${formatNumber(p.skip)} on loan here to the same patron already, left as they are`,
      ]
      : [
        p.create > 0 && `${plural(p.create, 'past loan', 'past loans')} ${done ? 'added' : 'to add'}`,
        p.skip > 0 && `${formatNumber(p.skip)} here already, left as they are`,
        (p.unknown ?? 0) > 0 && `${formatNumber(p.unknown ?? 0)} of copies not here, skipped`,
      ];
  const said = parts.filter(Boolean) as string[];
  const listed = said.length > 2 ? `${said.slice(0, -1).join(', ')} and ${said[said.length - 1]}` : said.join(' and ');
  return said.length ? `${listed}.` : 'Nothing to load.';
}

function Counts({ caption, rows }: { caption: string; rows: [string, number][] }) {
  if (rows.length === 0) return null;
  return (
    <table className="text-sm border border-lichen rounded-lg">
      <caption className="text-left text-sm font-medium text-ink mb-1 whitespace-nowrap">{caption}</caption>
      <tbody>
        {rows.map(([label, n]) => (
          <tr key={label} className="border-t border-lichen">
            <th scope="row" className="px-3 py-1 text-left font-normal text-ink">{label}</th>
            <td className="px-3 py-1 text-right text-ink tabular-nums">{formatNumber(n)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function MoveLoad({ orgId, kind }: { orgId: string; kind: Kind }) {
  const id = useId();
  const fileRef = useRef<HTMLInputElement>(null);
  const resultRef = useRef<HTMLHeadingElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [totals, setTotals] = useState<Totals | null>(null);
  const [progress, setProgress] = useState<{ done: number; rows: number; part: number; parts: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const noun = NOUNS[kind];
  const partRows = kind === 'history' ? HISTORY_PART_ROWS : LOAD_PART_ROWS;

  const focusResult = () => requestAnimationFrame(() => resultRef.current?.focus());
  const reset = () => { setPreview(null); setTotals(null); setProgress(null); setError(''); setStatus(''); };
  const blocked = !!preview && preview.problems_total > 0;

  const doPreview = async () => {
    if (!file) {
      setError('Choose a CSV file first.');
      fileRef.current?.focus();
      return;
    }
    setBusy(true);
    setError('');
    setTotals(null);
    setStatus('Reading the file');
    try {
      const r = await previewFile(kind, orgId, file);
      setPreview(r);
      setStatus(r.problems_total > 0
        ? `Preview ready: ${plural(r.problems_total, 'problem', 'problems')} to put right before loading.`
        : `Preview ready: ${summary(kind, r)}`);
      focusResult();
    } catch (e) {
      const m = getFriendlyErrorMessage(e);
      setError(m);
      setStatus(m);
    } finally {
      setBusy(false);
    }
  };

  const doLoad = async () => {
    if (!file || !preview || blocked) return;
    setBusy(true);
    setError('');
    const sum: Totals = { create: 0, skip: 0, holdings: 0, unknown: 0 };
    let parts: ReturnType<typeof csvParts> = [];
    let at = 0;
    try {
      parts = csvParts(await readText(file), partRows);
      let done = 0;
      for (; at < parts.length; at += 1) {
        const part = parts[at];
        setProgress({ done, rows: preview.rows, part: at + 1, parts: parts.length });
        setStatus(parts.length > 1 ? `Loading part ${at + 1} of ${parts.length}` : 'Loading');
        const body = new File([part.text], file.name, { type: 'text/csv' });
        const r = await loadFile(kind, orgId, body);
        sum.create += r.create;
        sum.skip += r.skip;
        sum.holdings += 'new_holdings' in r ? r.new_holdings : 0;
        sum.unknown += 'unknown' in r ? r.unknown : 0;
        done += part.rows;
      }
      setProgress(null);
      setPreview(null);
      setTotals(sum);
      setStatus(`Loaded: ${summary(kind, { create: sum.create, skip: sum.skip, new_holdings: sum.holdings, unknown: sum.unknown }, true)}`);
      focusResult();
    } catch (e) {
      const m = getFriendlyErrorMessage(e);
      // A part loads whole or not at all; those before it stay loaded.
      const said = at === 0
        ? `The file could not be loaded: ${m}`
        : `Part ${at + 1} of ${parts.length}, from line ${formatNumber(parts[at].firstLine)}, could not be loaded: ${m} `
          + `${at === 1 ? 'The first part is' : `The first ${formatNumber(at)} parts are`} loaded: `
          + `${summary(kind, { create: sum.create, skip: sum.skip, new_holdings: sum.holdings, unknown: sum.unknown }, true)} `
          + 'Load the file again to finish: what is here already is left as it is.';
      setProgress(null);
      setError(said);
      setStatus(said);
    } finally {
      setBusy(false);
    }
  };

  const copies = kind === 'copies' && preview ? preview as LibraryCopyLoad : null;
  const loans = kind === 'loans' && preview ? preview as LibraryLoanLoad : null;
  const history = kind === 'history' && preview ? preview as LibraryHistoryLoad : null;
  const parts = preview ? Math.ceil(preview.rows / partRows) : 0;

  return (
    <div className="space-y-4">
      <div role="status" aria-live="polite" className="sr-only">{status}</div>
      <form onSubmit={(e) => { e.preventDefault(); void doPreview(); }} className="space-y-3">
        <div>
          <label htmlFor={`${id}-file`} className="block text-sm font-medium text-ink mb-1">CSV file of {noun[1]}</label>
          <input
            ref={fileRef}
            id={`${id}-file`}
            type="file"
            accept=".csv,.tsv,.txt,text/csv,text/tab-separated-values,text/plain"
            aria-describedby={error ? `${id}-err` : `${id}-hint`}
            aria-invalid={!!error && !file}
            onChange={(e) => { setFile(e.target.files?.[0] ?? null); reset(); }}
            className="block text-sm text-ink file:mr-3 file:btn-secondary"
          />
          <p id={`${id}-hint`} className="text-xs text-archive mt-1">
            {HINTS[kind]}, the cells separated by commas, semicolons or tabs. Previewed whole, then loaded{' '}
            {formatNumber(partRows)} rows at a time.
          </p>
        </div>
        {error && <p id={`${id}-err`} role="alert" className="text-sm text-semantic-error">{error}</p>}
        <button type="submit" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} disabled={busy}>
          {busy && !progress ? 'Reading…' : 'Preview'}
        </button>
      </form>

      {preview && (
        <section aria-labelledby={`${id}-preview`} className="space-y-3">
          <h3 ref={resultRef} tabIndex={-1} id={`${id}-preview`} className="text-base font-semibold text-ink focus-visible:outline-none">
            Preview: {plural(preview.rows, noun[0], noun[1])} in the file
          </h3>
          <p className="text-sm text-ink">{summary(kind, preview)}</p>
          {preview.ignored_columns.length > 0 && (
            <p className="text-sm text-archive">Not read: {preview.ignored_columns.join(', ')}.</p>
          )}
          {blocked && (
            <div className="text-sm rounded p-3 text-semantic-error bg-semantic-error/10">
              <p className="font-medium">
                {plural(preview.problems_total, 'problem', 'problems')} to put right in the file before it can be loaded
              </p>
              <ul className="list-disc ml-5">
                {preview.problems.map((p) => <li key={`${p.line}-${p.message}`}>Line {formatNumber(p.line)}: {p.message}</li>)}
                {preview.problems_total > preview.problems.length && (
                  <li>and {formatNumber(preview.problems_total - preview.problems.length)} more</li>
                )}
              </ul>
            </div>
          )}
          {loans && loans.overdue > 0 && (
            <p className="text-sm text-ink">
              {plural(loans.overdue, 'loan is', 'loans are')} overdue already. Overdue notices, fines and declaring
              long-overdue loans lost apply to them from the next run, as to any loan.
            </p>
          )}
          {loans && loans.warnings_total > 0 && (
            <div className="text-sm rounded p-3 text-ink bg-semantic-warning/10">
              <p className="font-medium">
                {plural(loans.warnings_total, 'loan loads', 'loans load')} without a policy, as the circulation rules
                don&rsquo;t lend the copy to the patron. To give them one, change the rules or the copies first.
              </p>
              <ul className="list-disc ml-5">
                {loans.warnings.map((w) => <li key={`${w.line}-${w.message}`}>Line {formatNumber(w.line)}: {w.message}</li>)}
                {loans.warnings_total > loans.warnings.length && (
                  <li>and {formatNumber(loans.warnings_total - loans.warnings.length)} more</li>
                )}
              </ul>
            </div>
          )}
          {history && history.warnings_total > 0 && (
            <div className="text-sm rounded p-3 text-ink bg-semantic-warning/10">
              <p className="font-medium">{plural(history.warnings_total, 'row', 'rows')} to know about</p>
              <ul className="list-disc ml-5">
                {history.warnings.map((w) => <li key={`${w.line}-${w.message}`}>Line {formatNumber(w.line)}: {w.message}</li>)}
                {history.warnings_total > history.warnings.length && (
                  <li>and {formatNumber(history.warnings_total - history.warnings.length)} more</li>
                )}
              </ul>
            </div>
          )}
          {history && history.create > 0 && (
            <p className="text-sm text-ink">
              They come in without their patrons, as loans that have ended here stop naming them.{' '}
              {plural(history.with_borrower, 'loan has', 'loans have')} a card number of a patron here, so the
              statistics count that patron once with their later loans.
            </p>
          )}
          <div className="flex flex-wrap gap-4 items-start">
            {copies && (
              <>
                <Counts caption="By location" rows={copies.by_location.map((l) => [l.location ?? 'No location', l.copies])} />
                <Counts caption="By status" rows={[
                  ...copies.by_status.map((s): [string, number] => [s.label, s.copies]),
                  ...(copies.withdrawn ? [['Withdrawn', copies.withdrawn] as [string, number]] : []),
                ]} />
                <Counts caption="Record found by" rows={copies.matched_by.map((m) => [m.label, m.copies])} />
              </>
            )}
            {loans && <Counts caption="By loan policy" rows={loans.by_policy.map((p) => [p.policy ?? 'No policy', p.loans])} />}
            {history && (
              <>
                <Counts caption="By year lent" rows={history.by_year.map((y) => [String(y.year), y.loans])} />
                <Counts caption="By category" rows={history.by_category.map((c) => [c.category ?? 'No category', c.loans])} />
              </>
            )}
          </div>
          {!blocked && (
            <div className="space-y-1">
              <button type="button" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} disabled={busy || preview.create === 0} onClick={() => void doLoad()}>
                {busy ? 'Loading…' : `Load ${plural(preview.create, noun[0], noun[1])}`}
              </button>
              {parts > 1 && (
                <p className="text-xs text-archive">
                  In {formatNumber(parts)} parts, one after another: keep this page open until it says it&rsquo;s done.
                </p>
              )}
            </div>
          )}
          {progress && (
            <div className="space-y-1">
              <progress
                className="w-full max-w-md"
                value={progress.done}
                max={progress.rows}
                aria-label={`Loading ${noun[1]}`}
              />
              <p className="text-sm text-ink">
                Part {formatNumber(progress.part)} of {formatNumber(progress.parts)}: {formatNumber(progress.done)} of{' '}
                {plural(progress.rows, 'row', 'rows')} loaded.
              </p>
            </div>
          )}
          {copies && copies.copies.length > 0 && (
            // Focusable so keyboard users can scroll a wide table (axe scrollable-region-focusable).
            // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
            <div className="overflow-x-auto" role="region" aria-labelledby={`${id}-cap`} tabIndex={0}>
              <table className="w-full text-sm border border-lichen rounded-lg">
                <caption id={`${id}-cap`} className="text-left text-sm font-medium text-ink mb-1">
                  Copies to add{copies.create > copies.copies.length ? ` (first ${formatNumber(copies.copies.length)})` : ''}
                </caption>
                <thead className="bg-stone/50">
                  <tr>
                    <th scope="col" className={th}>Line</th>
                    <th scope="col" className={th}>Barcode</th>
                    <th scope="col" className={th}>Title</th>
                    <th scope="col" className={th}>Location</th>
                    <th scope="col" className={th}>Found by</th>
                  </tr>
                </thead>
                <tbody>
                  {copies.copies.map((c) => (
                    <tr key={c.line} className="border-t border-lichen align-top">
                      <td className="px-3 py-2 text-archive">{formatNumber(c.line)}</td>
                      <th scope="row" className="px-3 py-2 text-left font-normal text-ink">{c.barcode}</th>
                      <td className={td}>{c.title}</td>
                      <td className={td}>{c.location ?? 'No location'}</td>
                      <td className={td}>{c.matched_by}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {loans && loans.loans.length > 0 && (
            // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
            <div className="overflow-x-auto" role="region" aria-labelledby={`${id}-cap`} tabIndex={0}>
              <table className="w-full text-sm border border-lichen rounded-lg">
                <caption id={`${id}-cap`} className="text-left text-sm font-medium text-ink mb-1">
                  Loans to make{loans.create > loans.loans.length ? ` (first ${formatNumber(loans.loans.length)})` : ''}
                </caption>
                <thead className="bg-stone/50">
                  <tr>
                    <th scope="col" className={th}>Line</th>
                    <th scope="col" className={th}>Patron</th>
                    <th scope="col" className={th}>Copy</th>
                    <th scope="col" className={th}>Lent</th>
                    <th scope="col" className={th}>Due</th>
                    <th scope="col" className={th}>Policy</th>
                  </tr>
                </thead>
                <tbody>
                  {loans.loans.map((l) => (
                    <tr key={l.line} className="border-t border-lichen align-top">
                      <td className="px-3 py-2 text-archive">{formatNumber(l.line)}</td>
                      <th scope="row" className="px-3 py-2 text-left font-normal text-ink">{l.patron} ({l.card_number})</th>
                      <td className={td}>{l.title} ({l.barcode})</td>
                      <td className={td}>{formatDateTime(l.loaned_at)}</td>
                      <td className={td}>{formatDateTime(l.due_at)}</td>
                      <td className={td}>{l.policy ?? 'No policy'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {history && history.loans.length > 0 && (
            // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
            <div className="overflow-x-auto" role="region" aria-labelledby={`${id}-cap`} tabIndex={0}>
              <table className="w-full text-sm border border-lichen rounded-lg">
                <caption id={`${id}-cap`} className="text-left text-sm font-medium text-ink mb-1">
                  Past loans to add{history.create > history.loans.length ? ` (first ${formatNumber(history.loans.length)})` : ''}
                </caption>
                <thead className="bg-stone/50">
                  <tr>
                    <th scope="col" className={th}>Line</th>
                    <th scope="col" className={th}>Copy</th>
                    <th scope="col" className={th}>Lent</th>
                    <th scope="col" className={th}>Returned</th>
                    <th scope="col" className={th}>Category</th>
                  </tr>
                </thead>
                <tbody>
                  {history.loans.map((l) => (
                    <tr key={l.line} className="border-t border-lichen align-top">
                      <td className="px-3 py-2 text-archive">{formatNumber(l.line)}</td>
                      <th scope="row" className="px-3 py-2 text-left font-normal text-ink">{l.title} ({l.barcode})</th>
                      <td className={td}>{formatDateTime(l.loaned_at)}</td>
                      <td className={td}>{formatDateTime(l.returned_at)}</td>
                      <td className={td}>{l.category ?? 'No category'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {totals && (
        <section aria-labelledby={`${id}-done`} className="space-y-1">
          <h3 ref={resultRef} tabIndex={-1} id={`${id}-done`} className="text-base font-semibold text-ink focus-visible:outline-none">
            Loaded
          </h3>
          <p className="text-sm text-ink">
            {summary(kind, { create: totals.create, skip: totals.skip, new_holdings: totals.holdings, unknown: totals.unknown }, true)}
          </p>
        </section>
      )}
    </div>
  );
}
