import { useQuery } from '@tanstack/react-query';
import { Users } from 'lucide-react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../../lib/apiClient';
import { formatDateShort } from '@/lib/formatters';
import { EmptyState } from '../../components/ui/EmptyState';
import { Badge, Loaded, Table, type Tone } from '../../components/installation/parts';
import type { Organization } from './api';
import { OrganizationPage } from './OrganizationPage';

interface Person {
  user_id: string;
  email: string | null;
  name: string | null;
  role: string | null;
  /** Whether they may use this organization. */
  status: string;
  /** "invited" until they choose a password. */
  user_status: string | null;
  is_platform_admin: boolean;
  created_at: string | null;
}

function access(person: Person): { label: string; tone: Tone } {
  if (person.status !== 'active') return { label: 'Access ended', tone: 'plain' };
  if (person.user_status === 'invited') return { label: 'Invited', tone: 'info' };
  if (person.user_status && person.user_status !== 'active') return { label: 'Account closed', tone: 'plain' };
  return { label: 'Can sign in', tone: 'good' };
}

function People({ organization }: { organization: Organization }) {
  const id = organization.organization_id;
  const people = useQuery({
    queryKey: ['installation', 'people', id],
    queryFn: ({ signal }) => apiFetch<{ users: Person[] }>(`/platform/organizations/${id}/users`, { signal }),
  });
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-sm text-archive">
          An organization&apos;s own administrators invite people one at a time, change their roles and end their access, under
          Admin, Users.
        </p>
        <Link to={`/organizations/${id}/people/import`} className="btn-secondary">Add many from a file</Link>
      </div>
      <Loaded query={people} failed="The people could not be loaded.">
        {({ users }) =>
          users.length === 0 ? (
            <EmptyState icon={Users} title="No one yet" />
          ) : (
            <Table caption={`People in ${organization.name}`} columns={[{ label: 'Name' }, { label: 'Role' }, { label: 'Access' }, { label: 'Since' }]}>
              {users.map((p) => {
                const { label, tone } = access(p);
                return (
                  <tr key={p.user_id}>
                    <td>
                      <span className="font-medium text-ink">{p.name || p.email}</span>
                      {p.name && <span className="block break-all text-xs text-archive">{p.email}</span>}
                    </td>
                    <td>
                      {p.role ?? <span className="text-archive">None</span>}
                      {p.is_platform_admin && <span className="mt-1 block"><Badge tone="info">Runs this installation</Badge></span>}
                    </td>
                    <td><Badge tone={tone}>{label}</Badge></td>
                    <td className="whitespace-nowrap text-archive">{p.created_at ? formatDateShort(p.created_at) : ''}</td>
                  </tr>
                );
              })}
            </Table>
          )
        }
      </Loaded>
    </>
  );
}

export default function OrganizationPeoplePage() {
  return <OrganizationPage>{(organization) => <People organization={organization} />}</OrganizationPage>;
}
