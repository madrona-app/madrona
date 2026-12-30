import type { ReactNode } from 'react';
import { Building2 } from 'lucide-react';
import { useParams } from 'react-router-dom';
import { formatDateShort } from '@/lib/formatters';
import { EmptyState } from '../../components/ui/EmptyState';
import { Badge, Loaded, OrganizationStatus, Page } from '../../components/installation/parts';
import { useOrganizations, type Organization } from './api';

/** The frame of an organization's own pages: which one it is, and its tabs. */
export function OrganizationPage({ children }: { children: (organization: Organization) => ReactNode }) {
  const { organizationId = '' } = useParams<{ organizationId: string }>();
  const organizations = useOrganizations();
  const organization = organizations.data?.find((o) => o.organization_id === organizationId);
  const base = `/organizations/${organizationId}`;
  return (
    <Page
      icon={Building2}
      title={organization?.name ?? 'Organization'}
      back={{ to: '/organizations', label: 'Organizations' }}
      count={
        organization && (
          <span className="flex flex-wrap items-center gap-2">
            <OrganizationStatus status={organization.organization_status} />
            {organization.is_demo && <Badge tone="info">Sample records</Badge>}
            {organization.created_at && `Since ${formatDateShort(organization.created_at)}`}
          </span>
        )
      }
      tabs={
        organization && [
          { to: base, label: 'Details', end: true },
          { to: `${base}/apps`, label: 'Apps' },
          { to: `${base}/people`, label: 'People' },
        ]
      }
    >
      <Loaded query={organizations} failed="The organization could not be loaded.">
        {() => (organization ? children(organization) : <EmptyState icon={Building2} title="There is no such organization" />)}
      </Loaded>
    </Page>
  );
}
