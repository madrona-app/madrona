/**
 * LibraryInventoryPage — one inventory: scanning the shelves, and what it
 * found.
 *
 * Route: /organizations/:orgId/library/inventory/:inventoryId
 *
 * While it is open, staff with library.edit scan barcodes one by one (a
 * scanner types them and presses Enter; barcodes read while one is being
 * sent wait their turn and go together, in order) or load a handheld
 * scanner's file of them. Each scan says at once what the copy is doing:
 * on the shelf, shelved elsewhere (and where it belongs), out of shelf
 * order, on loan, missing and now found, and so on.
 *
 * Then the lists: what wasn't seen (which may be marked missing), what is
 * shelved elsewhere or out of order, on loan, not expected on the shelf,
 * found, declared lost, withdrawn, and unknown barcodes; and all of them as
 * one CSV file. Closing the inventory ends scanning and marking. One that
 * marked nothing missing may be deleted (library.delete).
 * Backend: routers/library_inventory.py, services/library_inventory.py.
 */
import { useId, useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ClipboardCheck, Download } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  closeLibraryInventory,
  deleteLibraryInventory,
  downloadLibraryInventoryResults,
  getLibraryInventory,
  getLibraryInventoryResults,
  libraryInventoriesQueryKey,
  libraryInventoryQueryKey,
  libraryInventoryResultsQueryKey,
  markLibraryInventoryMissing,
  scanLibraryInventory,
  type LibraryInventoryDetail,
  type LibraryInventoryResults,
  type LibraryInventoryScan,
} from '../../lib/api/library';
import { formatDateTime, formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import ConfirmDialog from '../../components/ConfirmDialog';
import { useFocusWhenLost } from '../../lib/focusWhenLost';
import { needsAttention, rangeText, scanSentence } from '../../components/library/inventoryText';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;
const buttonClass = `px-3 py-2 text-sm border border-lichen rounded-lg text-ink hover:bg-lichen/20 disabled:opacity-60 ${focusRing}`;
const BATCH = 1000;

function readText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ''));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(file);
  });
}

function Scanner({ orgId, inventory }: { orgId: string; inventory: LibraryInventoryDetail }) {
  const id = useId();
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const waiting = useRef<string[]>([]);
  // A ref, not state: a scanner types the next barcode before React renders.
  const sending = useRef(false);
  const [barcode, setBarcode] = useState('');
  const [said, setSaid] = useState<{ text: string; attention: boolean } | null>(null);
  const [error, setError] = useState('');
  const [progress, setProgress] = useState('');

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: libraryInventoryQueryKey(orgId, inventory.inventory_id) });
    void queryClient.invalidateQueries({ queryKey: libraryInventoryResultsQueryKey(orgId, inventory.inventory_id) });
    void queryClient.invalidateQueries({ queryKey: libraryInventoriesQueryKey(orgId) });
  };

  // Send what is waiting, in the order it was read, until nothing is.
  const send = async () => {
    if (sending.current) return;
    sending.current = true;
    try {
      while (waiting.current.length) {
        const barcodes = waiting.current.splice(0, BATCH);
        try {
          const { scans } = await scanLibraryInventory(orgId, inventory.inventory_id, barcodes);
          const last = scans[scans.length - 1];
          const attention = scans.filter(needsAttention);
          if (scans.length === 1 && last) {
            setSaid({ text: scanSentence(last), attention: needsAttention(last) });
          } else if (scans.length > 1) {
            setSaid({
              text: `Scanned ${formatNumber(scans.length)}. ${attention.length
                ? `${formatNumber(attention.length)} need seeing to; the last: ${scanSentence(attention[attention.length - 1])}`
                : 'All on the shelf, in place.'}`,
              attention: attention.length > 0,
            });
          }
          setError('');
        } catch (err) {
          setError(`${barcodes.length === 1 ? barcodes[0] : `${formatNumber(barcodes.length)} barcodes`} could not be scanned: ${getFriendlyErrorMessage(err)}`);
          waiting.current = [];
        }
      }
    } finally {
      sending.current = false;
      setProgress('');
      refresh();
    }
  };

  const scanOne = (e: FormEvent) => {
    e.preventDefault();
    const code = barcode.trim();
    if (!code) return;
    setBarcode('');
    waiting.current.push(code);
    void send();
    inputRef.current?.focus();
  };

  const loadFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    let text: string;
    try {
      text = await readText(file);
    } catch {
      setError(`${file.name} could not be read.`);
      return;
    }
    const codes = text.split(/[\r\n,;\t]+/).map((c) => c.trim()).filter(Boolean);
    if (!codes.length) { setError(`${file.name} has no barcodes in it.`); return; }
    setProgress(`Scanning ${formatNumber(codes.length)} barcodes from ${file.name}`);
    waiting.current.push(...codes);
    void send();
  };

  return (
    <div className="space-y-4">
      <form onSubmit={scanOne} className="flex flex-wrap items-end gap-3">
        <div className="flex-1 min-w-[12rem]">
          <label htmlFor={`${id}-barcode`} className="block text-sm font-medium text-ink mb-1">Barcode</label>
          <input id={`${id}-barcode`} ref={inputRef} value={barcode} onChange={(e) => setBarcode(e.target.value)}
            autoComplete="off" maxLength={100} className={`${fieldClass} font-mono`}
            aria-describedby={`${id}-hint`} />
        </div>
        <button type="submit" className={`px-4 py-2 bg-bark text-parchment rounded-lg hover:bg-copper-dark ${focusRing}`}>
          Scan
        </button>
        <div>
          <label htmlFor={`${id}-file`} className={`${buttonClass} inline-block cursor-pointer`}>
            Load a file of barcodes
          </label>
          <input id={`${id}-file`} type="file" accept=".txt,.csv,text/plain,text/csv" onChange={loadFile}
            className="sr-only" />
        </div>
      </form>
      <p id={`${id}-hint`} className="text-xs text-archive">
        Scan along the shelf, in order. A handheld scanner&apos;s file: one barcode a line.
      </p>
      <div role="status" aria-live="polite" className="min-h-[1.5rem] text-sm">
        {progress && <p className="text-ink">{progress}</p>}
        {said && (
          <p className={said.attention ? 'p-2 rounded bg-semantic-warning/10 border border-semantic-warning/30 text-ink'
            : 'text-semantic-success'}>
            {said.text}
          </p>
        )}
      </div>
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
    </div>
  );
}

function Tiles({ inventory }: { inventory: LibraryInventoryDetail }) {
  const c = inventory.counts;
  const tiles: [string, number][] = [
    ['Copies scanned', c.copies],
    ['On the shelf', c.by_outcome.shelf + c.by_outcome.found],
    ['Shelved elsewhere', c.misplaced],
    ['Out of shelf order', c.out_of_order],
    ['Not seen yet', inventory.not_seen],
  ];
  return (
    <dl className="grid grid-cols-2 sm:grid-cols-5 gap-3">
      {tiles.map(([label, n]) => (
        <div key={label} className="p-3 rounded-lg border border-lichen bg-parchment">
          <dt className="text-xs text-archive">{label}</dt>
          <dd className="text-lg font-semibold text-ink">{formatNumber(n)}</dd>
        </div>
      ))}
    </dl>
  );
}

function Recent({ scans }: { scans: LibraryInventoryScan[] }) {
  if (!scans.length) return <p className="text-sm text-archive">Nothing scanned yet.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">The latest scans, newest first</caption>
        <thead>
          <tr className="text-left text-archive border-b border-lichen">
            <th scope="col" className="py-2 pr-4 font-medium">Barcode</th>
            <th scope="col" className="py-2 pr-4 font-medium">Title</th>
            <th scope="col" className="py-2 pr-4 font-medium">Call number</th>
            <th scope="col" className="py-2 pr-4 font-medium">What it found</th>
            <th scope="col" className="py-2 pr-4 font-medium">Scanned</th>
          </tr>
        </thead>
        <tbody>
          {scans.map((s) => (
            <tr key={s.scan_id} className={`border-b border-lichen/60 align-top ${needsAttention(s) ? 'bg-semantic-warning/5' : ''}`}>
              <td className="py-2 pr-4 font-mono">{s.barcode}</td>
              <td className="py-2 pr-4">{s.title ?? '—'}</td>
              <td className="py-2 pr-4 font-mono text-xs">{s.call_number ?? ''}</td>
              <td className="py-2 pr-4">
                {s.outcome === 'status' && s.item_status ? `${s.outcome_label} (${s.item_status})` : s.outcome_label}
                {s.misplaced && <span className="block text-xs">Shelved elsewhere: belongs at {s.belongs_at}</span>}
                {s.out_of_order && <span className="block text-xs">Out of shelf order</span>}
              </td>
              <td className="py-2 pr-4 whitespace-nowrap">{formatDateTime(s.scanned_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function NotSeen({ orgId, inventory, list, canMark }: {
  orgId: string; inventory: LibraryInventoryDetail; list: LibraryInventoryResults['lists'][number]; canMark: boolean;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const markRef = useRef<HTMLButtonElement>(null);
  const saidRef = useRef<HTMLDivElement>(null);
  const [confirming, setConfirming] = useState(false);
  const [said, setSaid] = useState('');
  const [error, setError] = useState('');
  const ids = list.rows.map((r) => r.item_id).filter((x): x is string => !!x);
  const mark = useMutation({
    mutationFn: () => markLibraryInventoryMissing(orgId, inventory.inventory_id, [...chosen]),
    onSuccess: (r) => {
      setChosen(new Set());
      setError('');
      setSaid(`Marked ${formatNumber(r.marked)} ${r.marked === 1 ? 'copy' : 'copies'} missing.${r.skipped
        ? ` ${formatNumber(r.skipped)} had been seen meanwhile, so were left as they are.` : ''}`);
      void queryClient.invalidateQueries({ queryKey: libraryInventoryQueryKey(orgId, inventory.inventory_id) });
      void queryClient.invalidateQueries({ queryKey: libraryInventoryResultsQueryKey(orgId, inventory.inventory_id) });
      void queryClient.invalidateQueries({ queryKey: libraryInventoriesQueryKey(orgId) });
    },
    onError: (err) => setError(`The copies could not be marked missing: ${getFriendlyErrorMessage(err)}`),
  });
  const toggle = (itemId: string) => setChosen((now) => {
    const next = new Set(now);
    if (next.has(itemId)) next.delete(itemId); else next.add(itemId);
    return next;
  });
  const all = ids.length > 0 && ids.every((i) => chosen.has(i));
  // Marking the last of them takes the button away with the list: focus goes
  // to what was said.
  useFocusWhenLost(list.total, () => markRef.current ?? saidRef.current);
  return (
    <div className="space-y-3">
      {canMark && list.total > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <label className="inline-flex items-center gap-2 text-sm text-ink">
            <input type="checkbox" checked={all} onChange={() => setChosen(all ? new Set() : new Set(ids))} />
            Choose all {list.total > list.rows.length ? `${formatNumber(list.rows.length)} shown` : ''}
          </label>
          {/* aria-disabled, not disabled: it keeps focus once the copies are marked
              and none is chosen, instead of dropping it to the page. */}
          <button ref={markRef} type="button" aria-disabled={!chosen.size || mark.isPending || undefined}
            onClick={() => { if (chosen.size && !mark.isPending) setConfirming(true); }}
            className={`${buttonClass} aria-disabled:opacity-60 aria-disabled:cursor-not-allowed`}>
            Mark {formatNumber(chosen.size)} missing
          </button>
        </div>
      )}
      <div ref={saidRef} tabIndex={-1} role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">{said}</div>
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <ResultTable list={list} chosen={canMark ? chosen : undefined} onToggle={toggle} idPrefix={id} />
      <ConfirmDialog
        isOpen={confirming}
        onClose={() => setConfirming(false)}
        onConfirm={() => { setConfirming(false); mark.mutate(); }}
        title={`Mark ${formatNumber(chosen.size)} ${chosen.size === 1 ? 'copy' : 'copies'} missing?`}
        message={`${chosen.size === 1 ? "It wasn't scanned and hasn't" : "They weren't scanned and haven't"} been handled since the inventory began. A copy found later is made available again when it is scanned or checked in.`}
        confirmText="Mark missing"
        confirmStyle="danger"
      />
    </div>
  );
}

function ResultTable({ list, chosen, onToggle, idPrefix }: {
  list: LibraryInventoryResults['lists'][number];
  chosen?: Set<string>;
  onToggle?: (itemId: string) => void;
  idPrefix: string;
}) {
  const scanned = list.key !== 'not_seen';
  const where = list.key === 'misplaced';
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">{list.label}</caption>
        <thead>
          <tr className="text-left text-archive border-b border-lichen">
            {chosen && <th scope="col" className="py-2 pr-2 font-medium"><span className="sr-only">Choose</span></th>}
            <th scope="col" className="py-2 pr-4 font-medium">Barcode</th>
            <th scope="col" className="py-2 pr-4 font-medium">Title</th>
            <th scope="col" className="py-2 pr-4 font-medium">Call number</th>
            <th scope="col" className="py-2 pr-4 font-medium">{where ? 'Belongs at' : 'Location'}</th>
            <th scope="col" className="py-2 pr-4 font-medium">Status now</th>
            {scanned && <th scope="col" className="py-2 pr-4 font-medium">Scanned</th>}
          </tr>
        </thead>
        <tbody>
          {list.rows.map((r, i) => (
            <tr key={`${r.item_id ?? r.barcode}-${i}`} className="border-b border-lichen/60 align-top">
              {chosen && (
                <td className="py-2 pr-2">
                  {r.item_id && (
                    <input type="checkbox" id={`${idPrefix}-${r.item_id}`} checked={chosen.has(r.item_id)}
                      onChange={() => onToggle?.(r.item_id as string)}
                      aria-label={`Choose ${[r.barcode, r.title].filter(Boolean).join(', ')}`} />
                  )}
                </td>
              )}
              <td className="py-2 pr-4 font-mono">{r.barcode ?? '—'}</td>
              <td className="py-2 pr-4">{r.title ?? '—'}{r.copy_label && <span className="block text-xs text-archive">{r.copy_label}</span>}</td>
              <td className="py-2 pr-4 font-mono text-xs">{r.call_number ?? ''}</td>
              <td className="py-2 pr-4">{where ? r.belongs_at : r.location}</td>
              <td className="py-2 pr-4">{r.status ?? ''}</td>
              {scanned && <td className="py-2 pr-4 whitespace-nowrap">{formatDateTime(r.scanned_at)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      {list.total > list.rows.length && (
        <p className="text-xs text-archive mt-2">
          The first {formatNumber(list.rows.length)} of {formatNumber(list.total)}; the CSV file has them all.
        </p>
      )}
    </div>
  );
}

const LIST_HINTS: Record<string, string> = {
  not_seen: 'Belong here and are on the shelf by their status, but weren’t scanned or handled since the inventory began.',
  misplaced: 'Scanned here, but shelved somewhere else: take each where it belongs.',
  out_of_order: 'Filed before the copy scanned just before it: reshelve in call number order.',
  on_loan: 'On the shelf, though on loan: check them in at the desk.',
  status: 'Paged, in use, waiting on the hold shelf, in transit or in processing, but found on the shelf.',
  found: 'Were missing; now available again.',
  lost: 'Declared lost: take them back at the desk, which settles their charges.',
  withdrawn: 'Withdrawn from the collection, but still on the shelf.',
  unknown: 'No copy has these barcodes.',
};

function Results({ orgId, inventory, canMark }: { orgId: string; inventory: LibraryInventoryDetail; canMark: boolean }) {
  const id = useId();
  const [downloadSaid, setDownloadSaid] = useState('');
  const results = useQuery({
    queryKey: libraryInventoryResultsQueryKey(orgId, inventory.inventory_id),
    queryFn: () => getLibraryInventoryResults(orgId, inventory.inventory_id),
    enabled: !!orgId,
  });
  const download = async () => {
    setDownloadSaid('Preparing the file');
    try {
      const file = await downloadLibraryInventoryResults(orgId, inventory);
      const url = URL.createObjectURL(file.blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = file.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setDownloadSaid(`Downloaded ${file.filename}.`);
    } catch (err) {
      setDownloadSaid(`The file could not be made: ${getFriendlyErrorMessage(err)}`);
    }
  };
  if (results.isLoading) return <MadronaLoader />;
  if (results.isError || !results.data) {
    return <p role="alert" className="text-sm text-semantic-error">The results could not be loaded: {getFriendlyErrorMessage(results.error)}</p>;
  }
  const shown = results.data.lists.filter((l) => l.key === 'not_seen' || l.total > 0);
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={() => void download()} className={`${buttonClass} inline-flex items-center gap-2`}>
          <Download size={16} aria-hidden="true" />
          Download every list (CSV)
        </button>
        <span role="status" aria-live="polite" className="text-sm text-ink">{downloadSaid}</span>
      </div>
      {shown.map((list) => (
        <section key={list.key} aria-labelledby={`${id}-${list.key}`} className="space-y-2">
          <h3 id={`${id}-${list.key}`} className="text-base font-semibold text-ink">
            {list.label} <span className="text-archive font-normal">({formatNumber(list.total)})</span>
          </h3>
          <p className="text-xs text-archive">{LIST_HINTS[list.key]}</p>
          {list.key === 'not_seen' ? (
            list.total === 0
              ? <p className="text-sm text-semantic-success">Every copy that belongs here has been seen.</p>
              : <NotSeen orgId={orgId} inventory={inventory} list={list} canMark={canMark} />
          ) : (
            <ResultTable list={list} idPrefix={`${id}-${list.key}`} />
          )}
        </section>
      ))}
    </div>
  );
}

export default function LibraryInventoryPage() {
  const { orgId = '', inventoryId = '' } = useParams<{ orgId: string; inventoryId: string }>();
  const id = useId();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const [confirm, setConfirm] = useState<'close' | 'delete' | null>(null);
  const [actionError, setActionError] = useState('');
  const inventory = useQuery({
    queryKey: libraryInventoryQueryKey(orgId, inventoryId),
    queryFn: () => getLibraryInventory(orgId, inventoryId),
    enabled: !!orgId && !!inventoryId,
  });
  const close = useMutation({
    mutationFn: () => closeLibraryInventory(orgId, inventoryId),
    onSuccess: (detail) => {
      queryClient.setQueryData(libraryInventoryQueryKey(orgId, inventoryId), detail);
      void queryClient.invalidateQueries({ queryKey: libraryInventoriesQueryKey(orgId) });
      setActionError('');
    },
    onError: (err) => setActionError(`The inventory could not be closed: ${getFriendlyErrorMessage(err)}`),
  });
  const remove = useMutation({
    mutationFn: () => deleteLibraryInventory(orgId, inventoryId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: libraryInventoriesQueryKey(orgId) });
      navigate(`/organizations/${orgId}/library/inventory`);
    },
    onError: (err) => setActionError(`The inventory could not be deleted: ${getFriendlyErrorMessage(err)}`),
  });

  const back = (
    <Link to={`/organizations/${orgId}/library/inventory`} className={`${linkClass} text-sm`}>All inventories</Link>
  );
  if (inventory.isLoading) return <div className="max-w-5xl mx-auto px-4 py-6"><MadronaLoader /></div>;
  if (inventory.isError || !inventory.data) {
    return (
      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-3">
        {back}
        <p role="alert" className="text-sm text-semantic-error">
          The inventory could not be loaded: {getFriendlyErrorMessage(inventory.error)}
        </p>
      </div>
    );
  }
  const inv = inventory.data;
  const open = inv.status === 'open';
  const canEdit = hasPermission('library.edit');
  const canDelete = hasPermission('library.delete') && inv.marked_missing === 0;

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6 min-w-0">
      {back}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold text-ink flex items-center gap-2">
            <ClipboardCheck size={22} aria-hidden="true" className="text-bark" />
            {inv.name}
          </h1>
          <p className="text-sm text-accessible-gray mt-1">
            {inv.location} · <span className="font-mono">{rangeText(inv)}</span> · started {formatDateTime(inv.started_at)}
            {inv.started_by ? ` by ${inv.started_by}` : ''}
            {open ? '' : ` · closed ${formatDateTime(inv.closed_at)}${inv.closed_by ? ` by ${inv.closed_by}` : ''}`}
          </p>
          {inv.marked_missing > 0 && (
            <p className="text-sm text-ink mt-1">
              Marked {formatNumber(inv.marked_missing)} {inv.marked_missing === 1 ? 'copy' : 'copies'} missing.
            </p>
          )}
          {inv.notes && <p className="text-sm text-ink mt-1 whitespace-pre-line">{inv.notes}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          {open && canEdit && (
            <button type="button" onClick={() => setConfirm('close')} disabled={close.isPending} className={buttonClass}>
              Close the inventory
            </button>
          )}
          {canDelete && (
            <button type="button" onClick={() => setConfirm('delete')} disabled={remove.isPending} className={buttonClass}>
              Delete
            </button>
          )}
        </div>
      </div>
      {!open && <p className="text-sm text-archive">Closed: nothing more is scanned or marked missing.</p>}
      {actionError && <p role="alert" className="text-sm text-semantic-error">{actionError}</p>}

      <Tiles inventory={inv} />

      {open && canEdit && (
        <section aria-labelledby={`${id}-scan`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
          <div className="px-6 py-4 border-b border-lichen">
            <h2 id={`${id}-scan`} className="text-lg font-semibold text-ink">Scan</h2>
          </div>
          <div className="px-6 py-5"><Scanner orgId={orgId} inventory={inv} /></div>
        </section>
      )}

      <section aria-labelledby={`${id}-recent`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-recent`} className="text-lg font-semibold text-ink">Latest scans</h2>
        </div>
        <div className="px-6 py-5"><Recent scans={inv.recent} /></div>
      </section>

      <section aria-labelledby={`${id}-results`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-results`} className="text-lg font-semibold text-ink">What it found</h2>
        </div>
        <div className="px-6 py-5"><Results orgId={orgId} inventory={inv} canMark={open && canEdit} /></div>
      </section>

      <ConfirmDialog
        isOpen={confirm !== null}
        onClose={() => setConfirm(null)}
        onConfirm={() => {
          const what = confirm;
          setConfirm(null);
          if (what === 'close') close.mutate(); else remove.mutate();
        }}
        title={confirm === 'close' ? `Close ${inv.name}?` : `Delete ${inv.name}?`}
        message={confirm === 'close'
          ? 'Nothing more can be scanned or marked missing in it. Its lists stay.'
          : 'Its scans go with it. Copies found missing in it stay available.'}
        confirmText={confirm === 'close' ? 'Close it' : 'Delete'}
        confirmStyle={confirm === 'close' ? 'primary' : 'danger'}
      />
    </div>
  );
}
