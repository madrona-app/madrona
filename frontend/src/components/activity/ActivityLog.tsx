import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { ScrollText } from 'lucide-react';
import { apiFetch } from '../../lib/apiClient';
import { formatDateTime } from '@/lib/formatters';
import { EmptyState } from '../ui/EmptyState';
import { Loaded, Pager, Pills, Table } from '../installation/parts';
import { actionLabel, whatHappened, whoDid, type AuditLog } from './actions';

const LIMIT = 50;

const KINDS = [
  { value: '', label: 'Everything' },
  { value: 'people', label: 'Access and roles' },
  { value: 'sign_in', label: 'Signing in' },
  { value: 'other', label: 'Other' },
];

/** A day someone picked, as the moment it starts or ends where they are. */
function moment(day: string, end: boolean): string {
  return new Date(`${day}T${end ? '23:59:59.999' : '00:00:00'}`).toISOString();
}

/**
 * Who was invited, changed role, lost access or signed in: one organization's,
 * or every organization's when `organizations` is given to choose among.
 */
export function ActivityLog({ path, organizations }: {
  path: string;
  organizations?: { organization_id: string; name: string }[];
}) {
  const [filters, setFilters] = useState({ kind: '', organization: '', since: '', until: '' });
  const [offset, setOffset] = useState(0);
  const change = (to: Partial<typeof filters>) => {
    setFilters((f) => ({ ...f, ...to }));
    setOffset(0);
  };

  const params = new URLSearchParams({ limit: String(LIMIT), offset: String(offset) });
  if (filters.kind) params.set('kind', filters.kind);
  if (filters.organization) params.set('organization_id', filters.organization);
  if (filters.since) params.set('since', moment(filters.since, false));
  if (filters.until) params.set('until', moment(filters.until, true));

  const query = useQuery({
    queryKey: ['activity', path, filters, offset],
    queryFn: ({ signal }) => apiFetch<{ items: AuditLog[]; total: number }>(`${path}?${params}`, { signal }),
    placeholderData: keepPreviousData,
  });

  const columns = [
    { label: 'When' },
    { label: 'What' },
    ...(organizations ? [{ label: 'Organization' }] : []),
    { label: 'Who' },
    { label: 'Details' },
  ];

  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-x-4 gap-y-3 text-sm text-archive">
        <Pills label="Kind" options={KINDS} value={filters.kind} onChange={(kind) => change({ kind })} />
        {organizations && (
          <label className="flex flex-col gap-1">
            Organization
            <select className="input" value={filters.organization} onChange={(e) => change({ organization: e.target.value })}>
              <option value="">All</option>
              {organizations.map((o) => (
                <option key={o.organization_id} value={o.organization_id}>{o.name}</option>
              ))}
            </select>
          </label>
        )}
        <label className="flex flex-col gap-1">
          From
          <input type="date" className="input" value={filters.since} max={filters.until || undefined} onChange={(e) => change({ since: e.target.value })} />
        </label>
        <label className="flex flex-col gap-1">
          To
          <input type="date" className="input" value={filters.until} min={filters.since || undefined} onChange={(e) => change({ until: e.target.value })} />
        </label>
      </div>

      <Loaded query={query} failed="The activity could not be loaded.">
        {({ items, total }) =>
          items.length === 0 ? (
            <EmptyState icon={ScrollText} title="Nothing recorded" description="Nothing matches, or nothing has happened yet." />
          ) : (
            <>
              <Table caption="Activity" columns={columns}>
                {items.map((log) => (
                  <tr key={log.audit_log_id}>
                    <td className="whitespace-nowrap text-archive">{formatDateTime(log.created_at)}</td>
                    <td className="font-medium text-ink">{actionLabel(log.action)}</td>
                    {organizations && <td>{log.organization_name ?? <span className="text-archive">None</span>}</td>}
                    <td className="break-all">{whoDid(log)}</td>
                    <td className="break-words text-archive">{whatHappened(log)}</td>
                  </tr>
                ))}
              </Table>
              <Pager offset={offset} limit={LIMIT} total={total} onChange={setOffset} />
            </>
          )
        }
      </Loaded>
    </>
  );
}
