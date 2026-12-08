/**
 * IllSpreadsheetPage — the directory of libraries as a spreadsheet: every
 * library in a file, and libraries added and changed from one.
 *
 * Route: /organizations/:orgId/bridge/ill/libraries/spreadsheet     It takes ill.manage.
 * Backend: routers/ill_directory.py.
 */
import { useRef, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { FileSpreadsheet } from 'lucide-react';
import { exportIllDirectory, illKeys, loadIllDirectory, type IllDirectoryLoad, type IllDirectoryRow } from '../../../lib/api/ill';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { formatNumber } from '@/lib/formatters';
import { saveFile } from '../../../lib/saveFile';
import { useFocusWhenLost } from '../../../lib/focusWhenLost';
import { usePermissions } from '../../../hooks/usePermissions';
import { Labelled, PageHeader, Section, WideTable } from '../../../components/bridge/illUi';
import { button, focusRing, linkClass } from '../../../components/bridge/illStyles';

const MOST_MB = 2;
const libraries = (n: number) => `${formatNumber(n)} ${n === 1 ? 'library' : 'libraries'}`;

/** What a file does, or would do: “2 libraries added, 1 changed, 205 the same”. */
const counted = (l: IllDirectoryLoad) =>
  [l.add && `${libraries(l.add)} added`, l.change && `${l.add ? formatNumber(l.change) : libraries(l.change)} changed`,
    l.same && `${l.add || l.change ? formatNumber(l.same) : libraries(l.same)} the same`].filter(Boolean).join(', ') || 'No libraries';

function Problems({ load }: { load: IllDirectoryLoad }) {
  return (
    <div role="alert">
      <p className="text-sm font-medium text-semantic-error mb-2">
        {load.problems.length === 1 ? 'Something in it is wrong.' : `${formatNumber(load.problems.length)} things in it are wrong.`} Put {load.problems.length === 1 ? 'it' : 'them'} right in the spreadsheet, and choose the file again.
      </p>
      <WideTable label="What’s wrong">
        <table className="w-full text-sm" aria-label="What’s wrong">
          <thead>
            <tr className="text-left text-archive border-b border-lichen">
              <th scope="col" className="py-2 pr-4 font-medium">Line</th>
              <th scope="col" className="py-2 pr-4 font-medium">Library</th>
              <th scope="col" className="py-2 font-medium">What’s wrong</th>
            </tr>
          </thead>
          <tbody>
            {load.problems.map((p, i) => (
              <tr key={i} className="border-b border-lichen align-top">
                <td className="py-2 pr-4 text-ink">{formatNumber(p.line)}</td>
                <td className="py-2 pr-4 text-ink">{p.code ?? '—'}</td>
                <td className="py-2 text-ink">{p.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </WideTable>
    </div>
  );
}

function Changes({ rows }: { rows: IllDirectoryRow[] }) {
  return (
    <WideTable label="What changes">
      <table className="w-full text-sm" aria-label="What changes">
        <thead>
          <tr className="text-left text-archive border-b border-lichen">
            <th scope="col" className="py-2 pr-4 font-medium">Library</th>
            <th scope="col" className="py-2 font-medium">What changes</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.line} className="border-b border-lichen align-top">
              <th scope="row" className="py-2 pr-4 text-left font-normal text-ink">
                {r.name}<span className="block text-xs text-archive">{r.code}</span>
              </th>
              <td className="py-2 text-ink">
                {r.what === 'add' ? 'Added' : (
                  <dl>
                    {r.changes.map((c) => (
                      <div key={c.column} className="break-words">
                        <dt className="inline font-medium">{c.column}: </dt>
                        <dd className="inline whitespace-pre-line">{c.before || 'nothing'} → {c.after || 'nothing'}</dd>
                      </div>
                    ))}
                  </dl>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </WideTable>
  );
}

function Notes({ load }: { load: IllDirectoryLoad }) {
  return (
    <>
      {load.strangers.length > 0 && (
        <p className="text-sm text-ink break-words">
          {load.strangers.length === 1 ? 'This person isn’t' : 'These people aren’t'} in the organization, so can’t be put on a library’s staff until {load.strangers.length === 1 ? 'they’re' : 'they’ve been'} invited: {load.strangers.join(', ')}
        </p>
      )}
      {load.ignored.length > 0 && (
        <p className="text-sm text-ink break-words">{load.ignored.length === 1 ? 'This column isn’t' : 'These columns aren’t'} read: {load.ignored.join(', ')}</p>
      )}
    </>
  );
}

function Load({ orgId }: { orgId: string }) {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [checked, setChecked] = useState<IllDirectoryLoad | null>(null);
  const [loaded, setLoaded] = useState<IllDirectoryLoad | null>(null);
  const [busy, setBusy] = useState<'' | 'check' | 'load'>('');
  const [error, setError] = useState('');
  const doneRef = useRef<HTMLParagraphElement>(null);
  // Each file chosen has an input of its own: one already chosen can be chosen again.
  const [round, setRound] = useState(0);
  useFocusWhenLost(loaded, () => doneRef.current);

  const run = async (check: boolean) => {
    if (busy) return;
    if (!file) return setError('Choose a file.');
    if (file.size > MOST_MB * 1024 * 1024) return setError(`The file is larger than ${MOST_MB} MB. Load it in parts.`);
    setError('');
    setLoaded(null);
    setBusy(check ? 'check' : 'load');
    try {
      const said = await loadIllDirectory(orgId, file, check);
      if (check) {
        setChecked(said);
      } else {
        setLoaded(said);
        setChecked(null);
        setFile(null);
        setRound((r) => r + 1);
        void queryClient.invalidateQueries({ queryKey: illKeys.all(orgId) });
      }
    } catch (err) {
      setChecked(null);
      setError(getFriendlyErrorMessage(err));
    }
    setBusy('');
  };
  const good = checked && checked.problems.length === 0;
  return (
    <form noValidate aria-label="Load a spreadsheet" className="space-y-4"
      onSubmit={(e: FormEvent) => { e.preventDefault(); void run(true); }}>
      <Labelled label="Spreadsheet" hint={`Saved as “CSV UTF-8”, up to ${MOST_MB} MB.`}>
        {(ids) => (
          <input key={round} {...ids} type="file" accept=".csv,text/csv" aria-invalid={(!!error && !file) || undefined}
            onChange={(e) => { setFile(e.target.files?.[0] ?? null); setChecked(null); setLoaded(null); setError(''); }}
            className={`block max-w-full text-sm text-ink file:mr-3 file:btn-secondary rounded ${focusRing}`} />
        )}
      </Labelled>
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <button type="submit" aria-disabled={busy !== '' || undefined} className={checked ? button.tertiary : button.primary}>
        {busy === 'check' ? 'Checking…' : 'Check the file'}
      </button>
      <p ref={doneRef} tabIndex={-1} role="status" className="text-sm text-ink font-medium rounded focus:outline-none">
        {good && (checked.add || checked.change ? `If it’s loaded: ${counted(checked)}.` : `Nothing to load: ${counted(checked)}.`)}
        {loaded && `Loaded: ${counted(loaded)}.`}
      </p>
      {checked && !good && <Problems load={checked} />}
      {checked && <Notes load={checked} />}
      {good && checked.rows.length > 0 && (
        <>
          <Changes rows={checked.rows} />
          <button type="button" aria-disabled={busy !== '' || undefined} className={button.primary} onClick={() => void run(false)}>
            {busy === 'load' ? 'Loading…' : 'Load it'}
          </button>
        </>
      )}
      {loaded && <Notes load={loaded} />}
    </form>
  );
}

export default function IllSpreadsheetPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const download = async () => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const { blob, filename } = await exportIllDirectory(orgId);
      saveFile(blob, filename);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    }
    setBusy(false);
  };
  const back = <p className="mb-2 text-sm"><Link to={`/organizations/${orgId}/bridge/ill/libraries`} className={linkClass}>All libraries</Link></p>;
  return (
    <div className="max-w-4xl mx-auto">
      {back}
      <PageHeader icon={FileSpreadsheet} title="Libraries in a spreadsheet" intro="Add or change many libraries at once." />
      {!hasPermission('ill.manage')
        ? <p className="text-sm text-ink">It takes the permission to run interlibrary loan.</p>
        : (
          <>
            <Section title="Download" intro="Every library, with its entry, the libraries it asks first or never asks, and its staff. With none yet, the file has the columns to fill in.">
              <button type="button" aria-disabled={busy || undefined} className={button.secondary} onClick={() => void download()}>
                {busy ? 'Downloading…' : 'Download the libraries'}
              </button>
              {error && <p role="alert" className="text-sm text-semantic-error mt-2">{error}</p>}
            </Section>
            <Section title="Load" intro={(
              <ul className="list-disc pl-5 space-y-1">
                <li>Each row is a library, found by its code. A code that’s new adds a library.</li>
                <li>Only the columns in the file are changed. An empty cell empties what it’s for.</li>
                <li>Libraries that aren’t in the file stay as they are.</li>
              </ul>
            )}>
              <Load orgId={orgId} />
            </Section>
          </>
        )}
    </div>
  );
}
