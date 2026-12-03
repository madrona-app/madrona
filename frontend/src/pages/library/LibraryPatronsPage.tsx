/**
 * LibraryPatronsPage — the people registered to use the library.
 *
 * Route: /organizations/:orgId/library/patrons
 *
 * Find a patron by name (either order), card number or email, or list a
 * category or those whose registration has ended. The list shows enough to
 * find someone, not their address; LibraryPatronPage has the rest. Patrons
 * are personal data: seeing them takes library.patrons.view, which cataloguing
 * does not give. Those who may change patrons (library.patrons.edit) may also
 * load them from a CSV file (LibraryPatronLoadPage) and download the patrons
 * listed as one, every detail, in the columns the loader reads.
 */
import { useEffect, useId, useState } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Download, FileUp, IdCard, Plus } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { exportLibraryPatrons, getLibraryPatrons, getLibraryTypes, type PatronStatus } from '../../lib/api/library';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';

const LIMIT = 25;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

export default function LibraryPatronsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const uid = useId();
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [categoryId, setCategoryId] = useState('');
  const [status, setStatus] = useState<'' | PatronStatus | 'blocked'>('');
  const [offset, setOffset] = useState(0);
  const canRegister = hasPermission('library.patrons.edit');
  const base = `/organizations/${orgId}/library/patrons`;
  const location = useLocation();
  const carried = (location.state as { announcement?: string } | null)?.announcement;
  const [said, setSaid] = useState('');
  const [exporting, setExporting] = useState(false);
  const [exportSaid, setExportSaid] = useState('');
  const [exportError, setExportError] = useState('');

  // Said after deleting a patron, which comes back here: a moment after the
  // page appears, so screen readers notice the change.
  useEffect(() => {
    if (!carried) return undefined;
    const t = setTimeout(() => setSaid(carried), 50);
    return () => clearTimeout(t);
  }, [carried]);

  useEffect(() => {
    const t = setTimeout(() => { setDebounced(search.trim()); setOffset(0); }, 300);
    return () => clearTimeout(t);
  }, [search]);

  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ['library-patrons', orgId, debounced, categoryId, status, offset],
    queryFn: () => getLibraryPatrons(orgId!, {
      q: debounced || undefined, category_id: categoryId || undefined, status: status || undefined, limit: LIMIT, offset,
    }),
    enabled: !!orgId,
    placeholderData: keepPreviousData,
  });
  const { data: categories } = useQuery({
    queryKey: ['library-types', orgId, 'patron-categories', 'all'],
    queryFn: () => getLibraryTypes(orgId!, 'patron-categories', { include_inactive: true }),
    enabled: !!orgId,
  });

  const patrons = data?.items ?? [];
  const total = data?.total ?? 0;
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + LIMIT, total);
  const filtered = !!debounced || !!categoryId || !!status;

  const doExport = async () => {
    if (!orgId || exporting) return;
    setExporting(true);
    setExportError('');
    setExportSaid('Preparing the file');
    try {
      const file = await exportLibraryPatrons(orgId, {
        q: debounced || undefined, category_id: categoryId || undefined, status: status || undefined,
      });
      const url = URL.createObjectURL(file.blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = file.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setExportSaid(`Downloaded ${filtered ? 'the matching patrons' : 'every patron'} as ${file.filename}.`);
    } catch (e) {
      const m = getFriendlyErrorMessage(e);
      setExportError(m);
      setExportSaid(m);
    } finally {
      setExporting(false);
    }
  };

  let announcement = '';
  if (data && !isFetching) {
    announcement = filtered
      ? `${plural(total, 'patron matches', 'patrons match')}${debounced ? ` “${debounced}”` : ''}.`
      : `${plural(total, 'patron', 'patrons')}.`;
  }

  if (!orgId) return null;
  return (
    <div className="max-w-6xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-4 mb-3">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true">
              <IdCard size={28} className="text-bark" />
            </div>
            <div>
              <h1 className="text-2xl font-semibold text-ink">Patrons</h1>
              <p className="text-sm text-archive mt-0.5">{data ? plural(total, 'patron', 'patrons') : 'Loading…'}</p>
            </div>
          </div>
          <div className="flex flex-wrap gap-3 lg:justify-end">
            <Link to={`${base}/categories`} className={`btn btn-tertiary flex items-center min-h-[44px] ${focusRing}`}>
              Patron categories
            </Link>
            {canRegister && (
              <>
                <button
                  type="button"
                  onClick={() => void doExport()}
                  aria-disabled={exporting || undefined}
                  className={`btn btn-tertiary flex items-center gap-2 min-h-[44px] ${focusRing}`}
                >
                  <Download size={18} aria-hidden="true" />
                  {exporting ? 'Preparing…' : filtered ? 'Download these as CSV' : 'Download as CSV'}
                </button>
                <Link to={`${base}/load`} className={`btn btn-tertiary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
                  <FileUp size={18} aria-hidden="true" />
                  Load from a file
                </Link>
                <Link to={`${base}/new`} className={`btn btn-secondary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
                  <Plus size={18} aria-hidden="true" />
                  Register patron
                </Link>
              </>
            )}
          </div>
        </div>
        <p className="text-sm text-archive leading-relaxed">
          The people registered to use the library: researchers in the reading room now, borrowers once lending
          comes. What they ask for in the reading room is kept with their requests, which take their own permission.
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      <p role="status" aria-live="polite" className="sr-only">{exportSaid}</p>
      {exportError && (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-3 mb-4 text-sm text-semantic-error">
          Could not download the patrons: {exportError}
        </p>
      )}
      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>

      <div role="search" aria-label="Patrons" className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6 grid gap-4 sm:grid-cols-[2fr_1fr_1fr]">
        <div>
          <label htmlFor={`${uid}-search`} className="block text-sm font-medium text-ink mb-1">Search patrons</label>
          <input
            id={`${uid}-search`}
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-describedby={`${uid}-search-hint`}
            className={fieldClass}
          />
          <p id={`${uid}-search-hint`} className="text-xs text-archive mt-1">
            A name in either order, part of a card number, or an email address.
          </p>
        </div>
        <div>
          <label htmlFor={`${uid}-category`} className="block text-sm font-medium text-ink mb-1">Category</label>
          <select id={`${uid}-category`} value={categoryId} onChange={(e) => { setCategoryId(e.target.value); setOffset(0); }} className={fieldClass}>
            <option value="">All categories</option>
            {(categories?.items ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${uid}-status`} className="block text-sm font-medium text-ink mb-1">Status</label>
          <select
            id={`${uid}-status`}
            value={status}
            onChange={(e) => { setStatus(e.target.value as '' | PatronStatus | 'blocked'); setOffset(0); }}
            className={fieldClass}
          >
            <option value="">Any</option>
            <option value="current">Registration current</option>
            <option value="expired">Registration ended</option>
            <option value="blocked">Blocked</option>
          </select>
        </div>
      </div>

      {isLoading && !data ? (
        <div className="flex items-center justify-center min-h-[20vh]"><MadronaLoader label="Loading patrons…" /></div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load patrons: {(error as Error).message}
        </p>
      ) : patrons.length === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
          <h2 className="text-lg font-medium text-forest">{filtered ? 'No patrons match' : 'No patrons yet'}</h2>
        </div>
      ) : (
        <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
          <table className="w-full">
            <caption className="sr-only">Patrons by name{total > LIMIT ? `, showing ${first} to ${last} of ${total}` : ''}</caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Name</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Card number</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Category</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Registered until</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {patrons.map((p) => (
                <tr key={p.patron_id} className="align-top">
                  <th scope="row" className="px-4 py-3 text-left font-normal">
                    <Link to={`${base}/${p.patron_id}`} className={`text-bark hover:text-copper-dark font-medium rounded ${focusRing}`}>
                      {p.display_name}
                    </Link>
                    {p.email && <div className="text-sm text-archive">{p.email}</div>}
                    {p.blocked && <div className="text-sm text-semantic-error font-medium">Blocked</div>}
                  </th>
                  <td className="px-4 py-3 text-ink">{p.card_number || <span className="text-archive">None</span>}</td>
                  <td className="px-4 py-3 text-ink">{p.category_name || <span className="text-archive">None</span>}</td>
                  <td className="px-4 py-3 text-ink">
                    {p.expires_on ? formatDayShort(p.expires_on) : <span className="text-archive">Does not end</span>}
                    {p.status === 'expired' && <span className="block text-sm text-semantic-error">Ended</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {data && total > LIMIT && (
        <nav aria-label="Patron pages" className="mt-6 flex items-center justify-between">
          <p className="text-sm text-archive">Showing {first} to {last} of {formatNumber(total)}</p>
          <div className="flex gap-2">
            <button type="button" onClick={() => setOffset(Math.max(0, offset - LIMIT))} disabled={offset === 0} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
              Previous page
            </button>
            <button type="button" onClick={() => setOffset(offset + LIMIT)} disabled={offset + LIMIT >= total} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
              Next page
            </button>
          </div>
        </nav>
      )}
    </div>
  );
}
