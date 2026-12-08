/**
 * IllLibrariesPage — the directory of libraries that lend to one another.
 *
 * Route: /organizations/:orgId/bridge/ill/libraries
 *
 * Seeing it takes ill.view; adding a library, and closing every library,
 * ill.manage. Backend: routers/ill_libraries.py.
 */
import { useId, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Building2 } from 'lucide-react';
import { getIllLibraries, getIllMe, ILL_KIND_LABELS, illKeys, type IllLibrarySummary } from '../../../lib/api/ill';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../../hooks/usePermissions';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import IllClosures from '../../../components/bridge/IllClosures';
import { PageHeader, WideTable } from '../../../components/bridge/illUi';
import { button, fieldClass, linkClass } from '../../../components/bridge/illStyles';

const plain = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

const lending = (l: IllLibrarySummary) => {
  if (!l.is_active) return l.outside ? 'Not in use now' : 'Not in the group now';
  if (l.lends && l.borrows) return 'Lends and borrows';
  return l.lends ? 'Lends only' : l.borrows ? 'Borrows only' : 'Neither lends nor borrows';
};

export default function IllLibrariesPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const id = useId();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const manages = hasPermission('ill.manage');
  const [q, setQ] = useState('');
  const [kind, setKind] = useState('');
  const { data, error, isLoading } = useQuery({ queryKey: illKeys.libraries(orgId), queryFn: () => getIllLibraries(orgId) });
  const { data: me } = useQuery({ queryKey: illKeys.me(orgId), queryFn: () => getIllMe(orgId) });
  const mine = new Set(me?.libraries.map((l) => l.library_id));
  const all = data?.items ?? [];
  const words = plain(q).split(/\s+/).filter(Boolean);
  const shown = all.filter((l) => {
    const has = plain([l.name, l.code, l.city, l.state, l.contact_name, l.courier_stop].filter(Boolean).join(' '));
    return (!kind || l.kind === kind) && words.every((w) => has.includes(w));
  });
  const at = (l: IllLibrarySummary) => `/organizations/${orgId}/bridge/ill/libraries/${l.library_id}`;

  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader icon={Building2} title="Libraries" intro="The libraries that lend to one another."
        action={manages && (
          <div className="flex flex-wrap gap-2">
            <Link to={`/organizations/${orgId}/bridge/ill/libraries/new`} className={button.primary}>Add a library</Link>
            <Link to={`/organizations/${orgId}/bridge/ill/libraries/spreadsheet`} className={button.tertiary}>Use a spreadsheet</Link>
          </div>
        )} />
      {isLoading && <MadronaLoader />}
      {error && <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(error)}</p>}
      {data && all.length === 0 && (
        <p className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4 text-sm text-ink">
          There are none yet.{manages && ' Add one, or many from a spreadsheet, then choose the catalogs they are searched through.'}
        </p>
      )}
      {all.length > 0 && (
        <section aria-labelledby={`${id}-h`} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
          <h2 id={`${id}-h`} className="sr-only">Directory</h2>
          <div className="grid gap-3 sm:grid-cols-[2fr_1fr] mb-3">
            <div>
              <label htmlFor={`${id}-q`} className="block text-sm font-medium text-ink mb-1">Find a library</label>
              <input id={`${id}-q`} type="search" value={q} onChange={(e) => setQ(e.target.value)} className={fieldClass} />
            </div>
            <div>
              <label htmlFor={`${id}-kind`} className="block text-sm font-medium text-ink mb-1">Kind</label>
              <select id={`${id}-kind`} value={kind} onChange={(e) => setKind(e.target.value)} className={fieldClass}>
                <option value="">All</option>
                {Object.entries(ILL_KIND_LABELS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            </div>
          </div>
          <p role="status" className="text-sm text-archive mb-2">
            {shown.length === all.length ? `${formatNumber(all.length)} in all` : `${formatNumber(shown.length)} of ${formatNumber(all.length)}`}
          </p>
          <WideTable label="Libraries">
            <table className="w-full text-sm" aria-label="Libraries">
              <thead>
                <tr className="text-left text-archive border-b border-lichen">
                  <th scope="col" className="py-2 pr-4 font-medium">Library</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Place</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Lending</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Who to ask for</th>
                  <th scope="col" className="py-2 font-medium">Courier stop</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((l) => (
                  <tr key={l.library_id} className="border-b border-lichen align-top">
                    <th scope="row" className="py-2 pr-4 text-left font-normal">
                      <Link to={at(l)} className={linkClass}>{l.name}</Link>
                      <span className="block text-xs text-archive">
                        {[l.code, ILL_KIND_LABELS[l.kind], mine.has(l.library_id) && 'Yours'].filter(Boolean).join(' · ')}
                      </span>
                    </th>
                    <td className="py-2 pr-4 text-ink">{[l.city, l.state].filter(Boolean).join(', ') || '—'}</td>
                    <td className="py-2 pr-4 text-ink">
                      {lending(l)}
                      {l.closed_until && <span className="block text-xs text-archive">Closed until {formatDayShort(l.closed_until)}</span>}
                      {l.outside && <span className="block text-xs text-archive">Outside the group</span>}
                      {l.is_active && !l.outside && !l.searched && <span className="block text-xs text-archive">Catalog not searched</span>}
                    </td>
                    <td className="py-2 pr-4 text-ink">
                      {l.contact_name}
                      {l.email && <a href={`mailto:${l.email}`} className={`block ${linkClass}`}>{l.email}</a>}
                      {l.phone && <span className="block">{l.phone}</span>}
                      {!l.contact_name && !l.email && !l.phone && '—'}
                    </td>
                    <td className="py-2 text-ink">{l.courier_stop || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </WideTable>
        </section>
      )}
      {data && (manages || data.closures.length > 0) && (
        <IllClosures orgId={orgId} libraryId={null} title="When every library is closed"
          intro="Holidays, and days the courier doesn’t run. A library’s own days are in its entry."
          closures={data.closures} canEdit={manages}
          onChanged={() => queryClient.invalidateQueries({ queryKey: illKeys.libraries(orgId) })} />
      )}
    </div>
  );
}
