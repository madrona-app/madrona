import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Building2 } from 'lucide-react';
import { formatDateShort } from '@/lib/formatters';
import { EmptyState } from '../../components/ui/EmptyState';
import { Badge, Loaded, OrganizationStatus, Page, Table } from '../../components/installation/parts';
import { bytes, plural } from '../../components/installation/text';
import { useOrganizations, type Organization } from './api';
import { ORGANIZATIONS_TABS } from './tabs';

function Stored({ storage }: { storage: Organization['storage'] }) {
  // Only worth a line once it's within sight.
  const near = storage.usage_percent >= 90;
  return (
    <>
      {bytes(storage.total_used_bytes)}
      {storage.usage_percent >= 75 && (
        <span className={near ? 'block text-xs text-semantic-error' : 'block text-xs text-archive'}>
          {Math.round(storage.usage_percent)}% of {storage.limit_gb.toLocaleString()} GB
        </span>
      )}
    </>
  );
}

export default function OrganizationsPage() {
  const organizations = useOrganizations();
  const [search, setSearch] = useState('');
  const wanted = search.trim().toLowerCase();

  return (
    <Page
      icon={Building2}
      title="Organizations"
      count={organizations.data && plural(organizations.data.length, 'organization')}
      intro="Each has its own people, records and public site, and sees nothing of the others."
      action={<Link to="/organizations/new" className="btn-primary">New organization</Link>}
      tabs={ORGANIZATIONS_TABS}
    >
      <Loaded query={organizations} failed="The organizations could not be loaded.">
        {(all) => {
          const shown = all.filter((o) => !wanted || o.name.toLowerCase().includes(wanted) || o.slug.includes(wanted));
          return (
            <>
              {all.length > 5 && (
                <label className="mb-4 flex max-w-sm flex-col gap-1 text-sm text-archive">
                  Find an organization
                  <input type="search" className="input" value={search} onChange={(e) => setSearch(e.target.value)} />
                </label>
              )}
              {shown.length === 0 ? (
                <EmptyState icon={Building2} title={all.length ? 'None by that name' : 'No organizations yet'} />
              ) : (
                <Table
                  caption="Organizations"
                  columns={[
                    { label: 'Name' },
                    { label: 'Status' },
                    { label: 'Apps' },
                    { label: 'People', right: true },
                    { label: 'Stored', right: true },
                    { label: 'Since' },
                  ]}
                >
                  {shown.map((o) => (
                    <tr key={o.organization_id}>
                      <td>
                        <Link to={`/organizations/${o.organization_id}`} className="link-subtle font-medium">{o.name}</Link>
                        <span className="block text-xs text-archive">{o.slug}</span>
                      </td>
                      <td>
                        <span className="flex flex-wrap gap-1">
                          <OrganizationStatus status={o.organization_status} />
                          {o.is_demo && <Badge tone="info">Sample records</Badge>}
                        </span>
                      </td>
                      <td className="text-archive">{o.apps.map((a) => a.display_name).join(', ') || 'None'}</td>
                      <td className="text-right tabular-nums">{o.user_count.toLocaleString()}</td>
                      <td className="whitespace-nowrap text-right tabular-nums"><Stored storage={o.storage} /></td>
                      <td className="whitespace-nowrap text-archive">{o.created_at ? formatDateShort(o.created_at) : ''}</td>
                    </tr>
                  ))}
                </Table>
              )}
            </>
          );
        }}
      </Loaded>
    </Page>
  );
}
