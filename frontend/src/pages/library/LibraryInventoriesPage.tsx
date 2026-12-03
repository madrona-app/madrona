/**
 * LibraryInventoriesPage — the library's inventories (stocktaking).
 *
 * Route: /organizations/:orgId/library/inventory
 *
 * Start an inventory of a shelving location (and those inside it), from one
 * call number to another if only part of it is being taken, and see the
 * inventories open and closed. Each opens on its own page, where copies are
 * scanned (LibraryInventoryPage). Starting one takes library.edit.
 * Backend: routers/library_inventory.py, services/library_inventory.py.
 */
import { useId, useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ClipboardCheck } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  getLibraryInventories,
  getShelvingLocations,
  libraryInventoriesQueryKey,
  startLibraryInventory,
} from '../../lib/api/library';
import { formatDateTime, formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { rangeText } from '../../components/library/inventoryText';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const linkClass = `text-bark hover:text-copper-dark underline underline-offset-2 rounded ${focusRing}`;

function StartForm({ orgId }: { orgId: string }) {
  const id = useId();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [name, setName] = useState('');
  const [location, setLocation] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const locations = useQuery({
    queryKey: ['library-locations', orgId],
    queryFn: () => getShelvingLocations(orgId),
    enabled: !!orgId,
  });
  const start = useMutation({
    mutationFn: () => startLibraryInventory(orgId, {
      name: name.trim(), location_id: location, call_number_from: from.trim() || null,
      call_number_to: to.trim() || null, notes: notes.trim() || null,
    }),
    onSuccess: (inventory) => {
      void queryClient.invalidateQueries({ queryKey: libraryInventoriesQueryKey(orgId) });
      navigate(`/organizations/${orgId}/library/inventory/${inventory.inventory_id}`);
    },
    onError: (err) => setError(`The inventory could not be started: ${getFriendlyErrorMessage(err)}`),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) { setError('Give the inventory a name, such as Reading Room, spring.'); return; }
    if (!location) { setError('Choose the shelving location to take.'); return; }
    setError('');
    start.mutate();
  };
  return (
    <form onSubmit={submit} noValidate className="space-y-4" aria-describedby={error ? `${id}-error` : undefined}>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-name`} className="block text-sm font-medium text-ink mb-1">Name</label>
          <input id={`${id}-name`} value={name} onChange={(e) => setName(e.target.value)} maxLength={200}
            className={fieldClass} placeholder="Reading Room, spring" />
        </div>
        <div>
          <label htmlFor={`${id}-location`} className="block text-sm font-medium text-ink mb-1">Shelving location</label>
          <select id={`${id}-location`} value={location} onChange={(e) => setLocation(e.target.value)} className={fieldClass}
            aria-describedby={`${id}-location-hint`}>
            <option value="">Choose a location</option>
            {(locations.data?.items ?? []).filter((l) => l.is_active).map((l) => (
              <option key={l.location_id} value={l.location_id}>{l.path}</option>
            ))}
          </select>
          <p id={`${id}-location-hint`} className="text-xs text-archive mt-1">And every location inside it.</p>
        </div>
        <div>
          <label htmlFor={`${id}-from`} className="block text-sm font-medium text-ink mb-1">From call number</label>
          <input id={`${id}-from`} value={from} onChange={(e) => setFrom(e.target.value)} maxLength={100}
            className={`${fieldClass} font-mono`} placeholder="QA76" aria-describedby={`${id}-range-hint`} />
        </div>
        <div>
          <label htmlFor={`${id}-to`} className="block text-sm font-medium text-ink mb-1">To call number</label>
          <input id={`${id}-to`} value={to} onChange={(e) => setTo(e.target.value)} maxLength={100}
            className={`${fieldClass} font-mono`} placeholder="QA80" aria-describedby={`${id}-range-hint`} />
        </div>
      </div>
      <p id={`${id}-range-hint`} className="text-xs text-archive">
        Optional, to take part of the location. In shelf order; the last includes everything filed under it, so to QA76
        takes in QA76.73.
      </p>
      <div>
        <label htmlFor={`${id}-notes`} className="block text-sm font-medium text-ink mb-1">Notes</label>
        <textarea id={`${id}-notes`} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={4000} rows={2}
          className={fieldClass} />
      </div>
      {error && <p id={`${id}-error`} role="alert" className="text-sm text-semantic-error">{error}</p>}
      <button type="submit" disabled={start.isPending}
        className={`px-4 py-2 bg-bark text-parchment rounded-lg hover:bg-copper-dark disabled:opacity-60 ${focusRing}`}>
        {start.isPending ? 'Starting…' : 'Start the inventory'}
      </button>
    </form>
  );
}

export default function LibraryInventoriesPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const id = useId();
  const { hasPermission } = usePermissions();
  const inventories = useQuery({
    queryKey: libraryInventoriesQueryKey(orgId),
    queryFn: () => getLibraryInventories(orgId),
    enabled: !!orgId,
  });
  const items = inventories.data?.items ?? [];

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6 min-w-0">
      <div>
        <h1 className="text-xl font-semibold text-ink flex items-center gap-2">
          <ClipboardCheck size={22} aria-hidden="true" className="text-bark" />
          Inventory
        </h1>
        <p className="text-sm text-accessible-gray mt-1">
          Scan what is on the shelves of a location, then see what wasn&apos;t there, what is shelved in the wrong place
          or out of order, and what was never checked in.
        </p>
      </div>

      {hasPermission('library.edit') && (
        <section aria-labelledby={`${id}-start`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
          <div className="px-6 py-4 border-b border-lichen">
            <h2 id={`${id}-start`} className="text-lg font-semibold text-ink">Start an inventory</h2>
          </div>
          <div className="px-6 py-5"><StartForm orgId={orgId} /></div>
        </section>
      )}

      <section aria-labelledby={`${id}-list`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-list`} className="text-lg font-semibold text-ink">Inventories</h2>
        </div>
        <div className="px-6 py-5">
          {inventories.isLoading ? (
            <MadronaLoader />
          ) : inventories.isError ? (
            <p role="alert" className="text-sm text-semantic-error">
              The inventories could not be loaded: {getFriendlyErrorMessage(inventories.error)}
            </p>
          ) : items.length === 0 ? (
            <p className="text-sm text-archive">No inventory has been taken yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-archive border-b border-lichen">
                    <th scope="col" className="py-2 pr-4 font-medium">Inventory</th>
                    <th scope="col" className="py-2 pr-4 font-medium">Location</th>
                    <th scope="col" className="py-2 pr-4 font-medium">Call numbers</th>
                    <th scope="col" className="py-2 pr-4 font-medium">Started</th>
                    <th scope="col" className="py-2 pr-4 font-medium text-right">Scanned</th>
                    <th scope="col" className="py-2 pr-4 font-medium text-right">Marked missing</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((inv) => (
                    <tr key={inv.inventory_id} className="border-b border-lichen/60 align-top">
                      <td className="py-2 pr-4">
                        <Link to={`/organizations/${orgId}/library/inventory/${inv.inventory_id}`} className={linkClass}>
                          {inv.name}
                        </Link>
                        <span className="block text-xs text-archive">{inv.status === 'open' ? 'Open' : 'Closed'}</span>
                      </td>
                      <td className="py-2 pr-4">{inv.location}</td>
                      <td className="py-2 pr-4 font-mono text-xs">{rangeText(inv)}</td>
                      <td className="py-2 pr-4">
                        {formatDateTime(inv.started_at)}
                        {inv.started_by && <span className="block text-xs text-archive">{inv.started_by}</span>}
                      </td>
                      <td className="py-2 pr-4 text-right">{formatNumber(inv.scanned)}</td>
                      <td className="py-2 pr-4 text-right">{formatNumber(inv.marked_missing)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
