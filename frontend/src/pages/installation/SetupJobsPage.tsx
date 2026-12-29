import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { Building2 } from 'lucide-react';
import { apiFetch } from '../../lib/apiClient';
import { formatDateTime } from '@/lib/formatters';
import { EmptyState } from '../../components/ui/EmptyState';
import { Badge, Loaded, Page, Pager, Pills, Table } from '../../components/installation/parts';
import type { SetupJobs } from './api';
import { jobState, stepLabel } from './setup';
import { ORGANIZATIONS_TABS } from './tabs';

const LIMIT = 25;

const STATUSES = [
  { value: '', label: 'All' },
  { value: 'running', label: 'Under way' },
  { value: 'failed', label: 'Stopped' },
  { value: 'completed', label: 'Finished' },
];

export default function SetupJobsPage() {
  const [params, setParams] = useSearchParams();
  const status = params.get('status') ?? '';
  const [offset, setOffset] = useState(0);

  const query = new URLSearchParams({ limit: String(LIMIT), offset: String(offset), include_email: 'true' });
  if (status) query.set('status', status);
  const jobs = useQuery({
    queryKey: ['installation', 'set-up', status, offset],
    queryFn: ({ signal }) => apiFetch<SetupJobs>(`/platform/provision/jobs?${query}`, { signal }),
    placeholderData: keepPreviousData,
    refetchInterval: (q) => (q.state.data?.items.some((j) => j.status === 'running' || j.status === 'pending') ? 5000 : false),
  });

  return (
    <Page
      icon={Building2}
      title="Organizations"
      intro="Every time one was created, and how far that got."
      action={<Link to="/organizations/new" className="btn-primary">New organization</Link>}
      tabs={ORGANIZATIONS_TABS}
    >
      <div className="mb-4">
        <Pills
          label="How far it got"
          options={STATUSES}
          value={status}
          onChange={(value) => {
            setParams(value ? { status: value } : {}, { replace: true });
            setOffset(0);
          }}
        />
      </div>
      <Loaded query={jobs} failed="These could not be loaded.">
        {({ items, total }) =>
          items.length === 0 ? (
            <EmptyState icon={Building2} title="None" />
          ) : (
            <>
              <Table caption="Organizations being set up" columns={[{ label: 'Organization' }, { label: 'How far it got' }, { label: 'First administrator' }, { label: 'Started' }]}>
                {items.map((job) => {
                  const state = jobState(job);
                  const at = job.status === 'failed' ? job.error_step : job.current_step;
                  return (
                    <tr key={job.job_id}>
                      <td>
                        <Link to={`/organizations/set-up/${job.job_id}`} className="link-subtle font-medium">
                          {job.organization_slug ?? 'Unnamed'}
                        </Link>
                      </td>
                      <td>
                        <Badge tone={state.tone}>{state.label}</Badge>
                        {job.status !== 'completed' && at && at !== 'cancelled' && (
                          <span className="mt-1 block text-xs text-archive">{stepLabel(at)}</span>
                        )}
                      </td>
                      <td className="break-all text-archive">{job.admin_email}</td>
                      <td className="whitespace-nowrap text-archive">{job.created_at ? formatDateTime(job.created_at) : ''}</td>
                    </tr>
                  );
                })}
              </Table>
              <Pager offset={offset} limit={LIMIT} total={total} onChange={setOffset} />
            </>
          )
        }
      </Loaded>
    </Page>
  );
}
