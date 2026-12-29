import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { ScrollText } from 'lucide-react';
import { apiFetch } from '../../lib/apiClient';
import { formatDateTime } from '@/lib/formatters';
import { spaced } from '../../components/activity/actions';
import { EmptyState } from '../../components/ui/EmptyState';
import { Loaded, Page, Pager, Table } from '../../components/installation/parts';
import { plural } from '../../components/installation/text';
import { useOrganizations } from './api';
import { ACTIVITY_TABS } from './tabs';

const LIMIT = 50;

interface Entry {
  id: string;
  action: string;
  performer_name: string | null;
  performer_email: string | null;
  organization_name: string | null;
  details: Record<string, unknown> | null;
  created_at: string;
}

const ACTIONS: Record<string, string> = {
  org_created: 'Created',
  org_updated: 'Changed',
  org_deleted: 'Deleted',
  app_enabled: 'App turned on',
  app_disabled: 'App turned off',
  user_bulk_imported: 'People added from a file',
  widget_enabled: 'Visitor guide turned on',
  widget_disabled: 'Visitor guide turned off',
  sso_configured: 'Single sign-on set up',
};

const FIELDS: Record<string, string> = {
  name: 'name',
  slug: 'short name',
  status: 'status',
  is_demo: 'sample records',
  timezone: 'time zone',
  notice: 'notice',
};

function said(value: unknown): string {
  if (value === null || value === undefined || value === '') return 'nothing';
  if (typeof value === 'object') return String((value as { text?: string }).text ?? 'set');
  return String(value);
}

function details(entry: Entry): string {
  const d = entry.details ?? {};
  switch (entry.action) {
    case 'org_created':
      return d.admin_email ? `First administrator ${d.admin_email}` : '';
    case 'org_updated':
      return Object.entries((d.changes ?? {}) as Record<string, { from: unknown; to: unknown }>)
        .map(([field, { from, to }]) => `${FIELDS[field] ?? spaced(field)}: ${said(from)} → ${said(to)}`)
        .join('; ');
    case 'app_enabled':
    case 'app_disabled':
      return typeof d.app_key === 'string' ? d.app_key.charAt(0).toUpperCase() + d.app_key.slice(1) : '';
    case 'user_bulk_imported':
      return `${plural(Number(d.count ?? 0), 'person', 'people')} added`;
    default:
      return '';
  }
}

/** What was done to the organizations themselves, by whoever runs the installation. */
export default function OrganizationActivityPage() {
  const organizations = useOrganizations();
  const [action, setAction] = useState('');
  const [organization, setOrganization] = useState('');
  const [offset, setOffset] = useState(0);
  const params = new URLSearchParams({ limit: String(LIMIT), offset: String(offset) });
  if (action) params.set('action', action);
  if (organization) params.set('organization_id', organization);
  const log = useQuery({
    queryKey: ['installation', 'organization-activity', action, organization, offset],
    queryFn: ({ signal }) => apiFetch<{ items: Entry[]; total: number }>(`/platform/provisioning-logs?${params}`, { signal }),
    placeholderData: keepPreviousData,
  });

  return (
    <Page icon={ScrollText} title="Activity" intro="Organizations created, changed and deleted, and the apps they were given." tabs={ACTIVITY_TABS}>
      <div className="mb-4 flex flex-wrap items-end gap-4 text-sm text-archive">
        <label className="flex flex-col gap-1">
          What
          <select className="input" value={action} onChange={(e) => { setAction(e.target.value); setOffset(0); }}>
            <option value="">Everything</option>
            {Object.entries(ACTIONS).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          Organization
          <select className="input" value={organization} onChange={(e) => { setOrganization(e.target.value); setOffset(0); }}>
            <option value="">All</option>
            {organizations.data?.map((o) => <option key={o.organization_id} value={o.organization_id}>{o.name}</option>)}
          </select>
        </label>
      </div>
      <Loaded query={log} failed="The activity could not be loaded.">
        {({ items, total }) =>
          items.length === 0 ? (
            <EmptyState icon={ScrollText} title="Nothing recorded" />
          ) : (
            <>
              <Table caption="What was done to organizations" columns={[{ label: 'When' }, { label: 'What' }, { label: 'Organization' }, { label: 'Who' }, { label: 'Details' }]}>
                {items.map((e) => (
                  <tr key={e.id}>
                    <td className="whitespace-nowrap text-archive">{formatDateTime(e.created_at)}</td>
                    <td className="font-medium text-ink">{ACTIONS[e.action] ?? spaced(e.action)}</td>
                    {/* Once it's deleted only the entry still knows its name. */}
                    <td>{e.organization_name ?? (typeof e.details?.organization_name === 'string' ? e.details.organization_name : '')}</td>
                    <td className="break-all">{e.performer_email ?? e.performer_name ?? 'Unknown'}</td>
                    <td className="break-words text-archive">{details(e)}</td>
                  </tr>
                ))}
              </Table>
              <Pager offset={offset} limit={LIMIT} total={total} onChange={setOffset} />
            </>
          )
        }
      </Loaded>
    </Page>
  );
}
