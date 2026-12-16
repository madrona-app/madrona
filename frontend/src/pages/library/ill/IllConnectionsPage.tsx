/**
 * IllConnectionsPage — the systems interlibrary loan is connected to: each
 * library system's catalog, whether its connection works, and how it is copied
 * into the shared catalog that searches look in; and the interlibrary loan
 * systems that loans are passed to, for libraries outside the group.
 *
 * Route: /organizations/:orgId/library/ill/connections     It takes ill.manage.
 * Backend: routers/ill_catalogs.py, routers/ill_systems.py.
 */
import { useId, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Plug } from 'lucide-react';
import {
  copyIllCatalog, getIllCatalogs, getIllSystems, illKeys, uploadIllCatalog, type IllCatalog, type IllSystem,
} from '../../../lib/api/ill';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { formatDateTime, formatNumber, formatRelativeTime } from '@/lib/formatters';
import { usePermissions } from '../../../hooks/usePermissions';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { ILL_SYSTEM_KINDS } from '../../../components/ill/illSystems';
import { Labelled, PageHeader, Section, Tick, WideTable } from '../../../components/ill/illUi';
import { button, fieldClass, focusRing, linkClass } from '../../../components/ill/illStyles';

const MOST_MB = 30;
const LOOK_AGAIN = 5000;
const count = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;
const titles = (n: number) => count(n, 'title', 'titles');
const ago = (when: string | null) => formatRelativeTime(when).replace(/^(Just|Never)/, (w) => w.toLowerCase());

/** It is to be copied now, rather than tonight. */
const isSoon = (c: IllCatalog) => c.status === 'waiting' && (!c.next_at || new Date(c.next_at) <= new Date());
const isBusy = (c: IllCatalog) => c.is_active && (c.status === 'running' || (isSoon(c) && (c.harvest !== 'upload' || c.files.length > 0)));
const hasProblem = (c: IllCatalog) =>
  c.is_active && (c.works === false || c.status === 'failed' || (c.divided && c.without_copies > 0));

const usedBy = (libraries: string[]) => (libraries.length === 0 ? 'No library uses it'
  : libraries.length > 3 ? `${formatNumber(libraries.length)} libraries` : libraries.join(', '));

const note = 'block text-xs text-archive';
const problem = 'font-medium text-semantic-error';

function Connection({ catalog: c }: { catalog: IllCatalog }) {
  if (!c.is_active) return <>Turned off</>;
  if (!c.asked && c.works !== false) return <>Not asked: what’s copied from it is searched</>;
  if (c.works == null) return <>Not tried yet</>;
  return (
    <>
      {c.works ? 'Works' : <span className={problem}>Doesn’t work</span>}
      {c.check_message && <span className="block">{c.check_message}</span>}
      <span className={note}>Tried {ago(c.checked_at)}</span>
    </>
  );
}

function Copied({ catalog: c }: { catalog: IllCatalog }) {
  if (c.harvest === 'none') return <>Not copied: it’s searched each time</>;
  const has = c.shared && titles(c.records);
  return (
    <>
      {c.status === 'failed' && (
        <>
          <span className={`block ${problem}`}>Couldn’t be copied {ago(c.finished_at)}</span>
          {c.message && <span className="block">{c.message}</span>}
        </>
      )}
      {has && <span className="block">{has}</span>}
      {c.status === 'running' && <span className="block">Being copied now: {count(c.read, 'record', 'records')} so far</span>}
      {c.shared && c.status !== 'running' && <span className={note}>Copied {ago(c.succeeded_at)}</span>}
      {c.harvest === 'upload'
        ? (c.files.length > 0
          ? <span className="block">Waiting to be read: {c.files.join(', ')}</span>
          : !c.shared && c.status !== 'running' && c.status !== 'failed' && <span className="block">No file uploaded yet</span>)
        : c.status !== 'running' && c.is_active && (
          isSoon(c)
            ? <span className="block">To be copied in the next few minutes</span>
            : c.next_at && <span className={note}>Next: {formatDateTime(c.next_at)}</span>
        )}
      {c.divided && c.without_copies > 0 && (
        <span className="block">
          {titles(c.without_copies)} can’t be found: {c.without_copies === 1 ? 'its record doesn’t' : 'their records don’t'} say which library has {c.without_copies === 1 ? 'it' : 'them'}.
        </span>
      )}
    </>
  );
}

function UploadForm({ catalog, onUpload }: { catalog: IllCatalog; onUpload: (file: File, whole: boolean) => Promise<void> }) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [whole, setWhole] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [round, setRound] = useState(0);
  const upload = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setStatus('');
    if (!file) return setError('Choose a file.');
    if (file.size > MOST_MB * 1024 * 1024) return setError(`The file is larger than ${MOST_MB} MB. Zip it, or upload it in parts.`);
    setError('');
    setBusy(true);
    try {
      await onUpload(file, whole);
      setStatus(`${file.name} is uploaded. It’ll be read in the next few minutes.`);
      setFile(null);
      setRound(round + 1);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    }
    setBusy(false);
  };
  return (
    <form onSubmit={(e) => void upload(e)} noValidate aria-label={`Upload ${catalog.name}`} className="border border-lichen rounded-lg p-4 space-y-3">
      <Labelled label="File of records" hint={`MARC or MARCXML, up to ${MOST_MB} MB. It can be zipped or gzipped.`}>
        {(ids) => (
          <input key={round} {...ids} type="file" accept=".mrc,.marc,.dat,.xml,.zip,.gz" aria-invalid={!!error && !file}
            onChange={(e) => { setFile(e.target.files?.[0] ?? null); setError(''); }}
            className={`block max-w-full text-sm text-ink file:mr-3 file:btn-secondary rounded ${focusRing}`} />
        )}
      </Labelled>
      <fieldset>
        <legend className="text-sm font-medium text-ink mb-1">What’s in it</legend>
        {([[true, 'The whole catalog', 'What isn’t in the file is taken out.'], [false, 'Part of it', 'The rest stays as it is.']] as const).map(([value, label, hint]) => (
          <div key={label} className="flex items-start gap-2">
            <input type="radio" id={`${id}-${value}`} name={`${id}-whole`} checked={whole === value} onChange={() => setWhole(value)}
              aria-describedby={`${id}-${value}-hint`} className={`h-4 w-4 mt-0.5 ${focusRing}`} />
            <div>
              <label htmlFor={`${id}-${value}`} className="text-sm text-ink">{label}</label>
              <p id={`${id}-${value}-hint`} className="text-xs text-archive">{hint}</p>
            </div>
          </div>
        ))}
      </fieldset>
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" aria-disabled={busy || undefined} className={button.primary}>{busy ? 'Uploading…' : 'Upload'}</button>
        <p role="status" className="text-sm text-ink">{status}</p>
      </div>
    </form>
  );
}

function Row({ catalog: c, to, onCopy, onUpload }: {
  catalog: IllCatalog;
  to: string;
  onCopy: () => void;
  onUpload: (file: File, whole: boolean) => Promise<void>;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const busy = isBusy(c);
  return (
    <>
      <tr className="border-t border-lichen align-top">
        <th scope="row" className="py-3 pr-4 text-left font-normal text-ink">
          <span id={`${id}-name`}><Link to={to} className={linkClass}>{c.name}</Link></span>
          <span className={note}>
            {c.system_label} · {usedBy(c.libraries)}
          </span>
        </th>
        <td className="py-3 pr-4 text-ink"><Connection catalog={c} /></td>
        <td className="py-3 pr-4 text-ink"><Copied catalog={c} /></td>
        <td className="py-3 whitespace-nowrap text-right">
          {c.is_active && c.harvest === 'upload' && (
            <button type="button" aria-expanded={open} aria-controls={`${id}-upload`} aria-describedby={`${id}-name`}
              onClick={() => setOpen(!open)} className={button.secondary}>
              Upload
            </button>
          )}
          {c.is_active && (c.harvest === 'oai' || c.harvest === 'url') && (
            <button type="button" aria-disabled={busy || undefined} aria-describedby={`${id}-name`}
              onClick={() => { if (!busy) onCopy(); }} className={button.secondary}>
              Copy now
            </button>
          )}
        </td>
      </tr>
      {c.is_active && c.harvest === 'upload' && (
        <tr id={`${id}-upload`} hidden={!open}>
          <td colSpan={4} className="pb-4">{open && <UploadForm catalog={c} onUpload={onUpload} />}</td>
        </tr>
      )}
    </>
  );
}

/** Where it stands with messages to another interlibrary loan system. */
function Telling({ system: s }: { system: IllSystem }) {
  if (!s.is_active) return <>Turned off</>;
  if (!s.failed && !s.waiting) return <>Nothing waiting</>;
  return (
    <>
      {s.failed > 0 && <span className={`block ${problem}`}>{count(s.failed, 'message', 'messages')} couldn’t be sent</span>}
      {s.waiting > 0 && <span className="block">{count(s.waiting, 'message', 'messages')} waiting to be sent</span>}
    </>
  );
}

/** The interlibrary loan systems that loans are passed to. */
function Systems({ orgId, base }: { orgId: string; base: string }) {
  const { data, error } = useQuery({ queryKey: illKeys.systems(orgId), queryFn: () => getIllSystems(orgId), refetchOnMount: 'always' });
  const systems = data?.items ?? [];
  return (
    <Section title="Other loan systems" intro="What loans are passed to, for libraries outside your group."
      action={<Link to={`${base}/new/system`} className={button.secondary}>Connect a loan system</Link>}>
      {error && <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(error)}</p>}
      {data && systems.length === 0 && <p className="text-sm text-ink">None is connected.</p>}
      {systems.length > 0 && (
        <WideTable label="Other loan systems">
          <table className="w-full text-sm" aria-label="Other loan systems">
            <thead>
              <tr className="text-left text-archive">
                <th scope="col" className="py-2 pr-4 font-medium">System</th>
                <th scope="col" className="py-2 font-medium">Messages to it</th>
              </tr>
            </thead>
            <tbody>
              {systems.map((s) => (
                <tr key={s.connector_instance_id} className="border-t border-lichen align-top">
                  <th scope="row" className="py-3 pr-4 text-left font-normal text-ink">
                    <Link to={`${base}/${s.connector_instance_id}`} className={linkClass}>{s.name}</Link>
                    <span className={note}>{ILL_SYSTEM_KINDS[s.kind].label} · {usedBy(s.libraries)}</span>
                  </th>
                  <td className="py-3 text-ink"><Telling system={s} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </WideTable>
      )}
    </Section>
  );
}

export default function IllConnectionsPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const manages = hasPermission('ill.manage');
  const [q, setQ] = useState('');
  const [onlyProblems, setOnlyProblems] = useState(false);
  const [status, setStatus] = useState('');
  const [failed, setFailed] = useState('');
  const key = illKeys.catalogs(orgId);
  const { data, error, isLoading } = useQuery({
    queryKey: key,
    queryFn: () => getIllCatalogs(orgId),
    enabled: manages,
    // How things stand now, whatever was kept.
    refetchOnMount: 'always',
    refetchInterval: (query) => (query.state.data?.items.some(isBusy) ? LOOK_AGAIN : false),
  });
  const keep = (saved: IllCatalog) => queryClient.setQueryData<{ items: IllCatalog[] }>(key, (had) => had && ({
    items: had.items.map((c) => (c.connector_instance_id === saved.connector_instance_id ? saved : c)),
  }));
  const copy = async (c: IllCatalog) => {
    setStatus('');
    setFailed('');
    try {
      keep(await copyIllCatalog(orgId, c.connector_instance_id));
      setStatus(`${c.name} will be copied in the next few minutes.`);
    } catch (err) {
      setFailed(`${c.name}: ${getFriendlyErrorMessage(err)}`);
    }
  };
  const upload = (c: IllCatalog) => async (file: File, whole: boolean) => {
    keep(await uploadIllCatalog(orgId, c.connector_instance_id, file, whole));
  };

  if (!manages) return <p className="max-w-6xl mx-auto text-sm text-ink">Seeing this takes the permission to run interlibrary loan.</p>;
  const all = data?.items ?? [];
  const problems = all.filter(hasProblem);
  const shared = all.filter((c) => c.shared && c.is_active);
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = (onlyProblems ? problems : all).filter((c) => {
    const has = [c.name, c.system_label, ...c.libraries].join(' ').toLowerCase();
    return words.every((w) => has.includes(w));
  });
  const connections = `/organizations/${orgId}/library/ill/connections`;
  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader icon={Plug} title="Connections" intro="The catalogs that are searched, and the systems loans are passed to."
        action={<Link to={`${connections}/new/library`} className={button.primary}>Connect a library</Link>} />
      <Section title="Catalogs" intro="What searches look in, and whether each library’s system is working.">
        {isLoading && <MadronaLoader />}
        {error && <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(error)}</p>}
        {data && all.length === 0 && <p className="text-sm text-ink">No library system is connected yet.</p>}
        {all.length > 0 && (<>
          <p className="text-sm text-ink mb-3">
            {formatNumber(shared.length)} of {count(all.length, 'catalog is', 'catalogs are')} copied into the shared catalog
            {shared.length > 0 && `, with ${titles(shared.reduce((n, c) => n + c.records, 0))}`}.{' '}
            {problems.length === 0 ? 'None has a problem.' : `${formatNumber(problems.length)} ${problems.length === 1 ? 'has' : 'have'} a problem.`}
          </p>
          <div className="grid gap-3 sm:grid-cols-2 sm:items-end mb-3">
            <Labelled label="Find a catalog">
              {(ids) => <input {...ids} type="search" value={q} onChange={(e) => setQ(e.target.value)} className={fieldClass} />}
            </Labelled>
            <div className="pb-2"><Tick label="Only those with a problem" checked={onlyProblems} onChange={setOnlyProblems} /></div>
          </div>
          <p role="status" className="text-sm text-ink">{status}</p>
          {failed && <p role="alert" className="text-sm text-semantic-error">{failed}</p>}
          {shown.length === 0 ? <p className="text-sm text-ink">None fit.</p> : (
            <WideTable label="Catalogs">
              <table className="w-full text-sm" aria-label="Catalogs">
                <thead>
                  <tr className="text-left text-archive">
                    <th scope="col" className="py-2 pr-4 font-medium">Catalog</th>
                    <th scope="col" className="py-2 pr-4 font-medium">Connection</th>
                    <th scope="col" className="py-2 pr-4 font-medium">In the shared catalog</th>
                    <td className="py-2" />
                  </tr>
                </thead>
                <tbody>
                  {shown.map((c) => (
                    <Row key={c.connector_instance_id} catalog={c} onCopy={() => void copy(c)} onUpload={upload(c)}
                      to={`${connections}/${c.connector_instance_id}`} />
                  ))}
                </tbody>
              </table>
            </WideTable>
          )}
        </>)}
      </Section>
      <Systems orgId={orgId} base={connections} />
    </div>
  );
}
