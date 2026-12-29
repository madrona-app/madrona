import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { AlertTriangle, CheckCircle2, LayoutDashboard } from 'lucide-react';
import { apiFetch } from '../../lib/apiClient';
import { getEmailStats } from '../../lib/api';
import { formatRelativeTime } from '@/lib/formatters';
import { actionLabel, whatHappened, whoDid, type AuditLog } from '../../components/activity/actions';
import { Badge, Loaded, Page, Panel } from '../../components/installation/parts';
import { bytes, plural } from '../../components/installation/text';
import { useOrganizations, useServerStatus, type Organization, type ServerStatus, type SetupJobs } from './api';
import { SERVICES, serviceState } from './services';

interface Stats {
  organizations: number;
  users: number;
  storage_bytes: number;
}

interface Errors {
  total: number;
  alerts_to: number;
}

function Figure({ to, label, value, detail }: { to: string; label: string; value: string; detail?: string }) {
  return (
    <Link
      to={to}
      className="card block p-4 text-ink no-underline transition-colors hover:border-archive focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2"
    >
      <span className="block text-sm text-archive">{label}</span>
      <span className="mt-1 block font-serif text-3xl font-semibold tabular-nums">{value}</span>
      {detail && <span className="mt-1 block text-xs text-archive">{detail}</span>}
    </Link>
  );
}

const MONTH = 30 * 24 * 60 * 60 * 1000;

/** Set-up that broke lately, and that nobody stopped on purpose. */
function unfinished(jobs?: SetupJobs): number {
  return (jobs?.items ?? []).filter(
    (j) => j.error_step !== 'cancelled' && j.created_at !== null && Date.now() - Date.parse(j.created_at) < MONTH,
  ).length;
}

interface Attention {
  to: string;
  text: string;
}

function needsAttention({ server, failed, errors, organizations, unreachable }: {
  server?: ServerStatus;
  failed: number;
  errors?: Errors;
  organizations?: Organization[];
  unreachable?: number;
}): Attention[] {
  const found: Attention[] = [];
  for (const { key, label } of SERVICES) {
    const service = server?.services[key];
    if (!service) continue;
    const { label: state, tone } = serviceState(key, service);
    if (tone === 'bad' || tone === 'warning') found.push({ to: '/server', text: `${label}: ${state.toLowerCase()}` });
  }
  if (failed) {
    found.push({ to: '/organizations/set-up?status=failed', text: `Setting up ${plural(failed, 'organization')} did not finish` });
  }
  for (const o of organizations ?? []) {
    if (o.storage.usage_percent >= 90) {
      found.push({ to: `/organizations/${o.organization_id}`, text: `${o.name} has used ${Math.round(o.storage.usage_percent)}% of its storage` });
    }
  }
  if (unreachable) {
    found.push({ to: '/activity/email', text: `Email no longer reaches ${plural(unreachable, 'person', 'people')}` });
  }
  if (errors && errors.alerts_to === 0) {
    found.push({ to: '/errors', text: 'No one is emailed when something breaks' });
  }
  return found;
}

export default function OverviewPage() {
  const stats = useQuery({
    queryKey: ['installation', 'stats'],
    queryFn: ({ signal }) => apiFetch<Stats>('/admin/dashboard-stats', { signal }),
  });
  const errors = useQuery({
    queryKey: ['installation', 'errors-this-week'],
    queryFn: ({ signal }) => apiFetch<Errors>('/platform/errors?days=7&limit=1', { signal }),
  });
  const failed = useQuery({
    queryKey: ['installation', 'failed-set-up'],
    queryFn: ({ signal }) => apiFetch<SetupJobs>('/platform/provision/jobs?status=failed&limit=25', { signal }),
  });
  const email = useQuery({ queryKey: ['installation', 'email-stats'], queryFn: getEmailStats });
  const recent = useQuery({
    queryKey: ['installation', 'recent-activity'],
    queryFn: ({ signal }) => apiFetch<{ items: AuditLog[] }>('/platform/audit-logs?limit=8', { signal }),
  });
  const organizations = useOrganizations();
  const server = useServerStatus();

  const attention = needsAttention({
    server: server.data,
    failed: unfinished(failed.data),
    errors: errors.data,
    organizations: organizations.data,
    unreachable: email.data && email.data.user_email_status.bounced + email.data.user_email_status.complaint,
  });
  const checks = [server, failed, errors, organizations, email];
  const checking = checks.some((q) => q.isPending);
  const unchecked = checks.some((q) => q.isError);
  const version = server.data?.environment.version;

  return (
    <Page
      icon={LayoutDashboard}
      title="Overview"
      count={version && `Madrona ${version}`}
      intro="Everything on this installation, across all of its organizations."
    >
      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Figure to="/organizations" label="Organizations" value={stats.data ? stats.data.organizations.toLocaleString() : '–'} />
        <Figure to="/organizations" label="People" value={stats.data ? stats.data.users.toLocaleString() : '–'} />
        <Figure to="/organizations" label="Stored" value={stats.data ? bytes(stats.data.storage_bytes) : '–'} detail="Files, records and search" />
        <Figure to="/errors" label="Kinds of error" value={errors.data ? errors.data.total.toLocaleString() : '–'} detail="In the last 7 days" />
      </div>
      {stats.isError && <p role="alert" className="mb-4 text-sm text-semantic-error">The figures could not be loaded: {stats.error.message}</p>}

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Needs attention">
          {attention.length > 0 && (
            <ul className="divide-y divide-lichen">
              {attention.map((a) => (
                <li key={a.text} className="flex items-start gap-2 py-2 text-sm">
                  <AlertTriangle size={16} className="mt-0.5 shrink-0 text-semantic-warning" aria-hidden="true" />
                  <Link to={a.to} className="link-subtle">{a.text}</Link>
                </li>
              ))}
            </ul>
          )}
          {attention.length === 0 && !checking && !unchecked && (
            <p className="flex items-center gap-2 text-sm text-ink">
              <CheckCircle2 size={16} className="shrink-0 text-semantic-success" aria-hidden="true" />
              Nothing does.
            </p>
          )}
          {checking && <p className="py-2 text-sm text-archive">Checking…</p>}
          {unchecked && !checking && <p className="py-2 text-sm text-archive">Some of it could not be checked.</p>}
        </Panel>

        <Panel title="Server" action={<Link to="/server" className="text-sm">All of it</Link>}>
          <Loaded query={server} failed="The server's state could not be read.">
            {(data) => (
              <ul className="divide-y divide-lichen">
                {SERVICES.filter(({ key }) => data.services[key] && data.services[key].status !== 'disabled').map(({ key, label }) => {
                  const state = serviceState(key, data.services[key]);
                  return (
                    <li key={key} className="flex items-center justify-between py-2 text-sm">
                      {label}
                      <Badge tone={state.tone}>{state.label}</Badge>
                    </li>
                  );
                })}
              </ul>
            )}
          </Loaded>
        </Panel>

        <Panel title="Lately" className="lg:col-span-2" action={<Link to="/activity" className="text-sm">All activity</Link>}>
          <Loaded query={recent} failed="The activity could not be loaded.">
            {({ items }) =>
              items.length === 0 ? (
                <p className="text-sm text-archive">Nothing yet.</p>
              ) : (
                <ul className="divide-y divide-lichen">
                  {items.map((log) => (
                    <li key={log.audit_log_id} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2 text-sm">
                      <span className="min-w-0 break-words">
                        <span className="font-medium text-ink">{actionLabel(log.action)}</span>{' '}
                        <span className="text-archive">{[whatHappened(log), `by ${whoDid(log)}`].filter(Boolean).join(', ')}</span>
                      </span>
                      <span className="text-xs text-archive">
                        {[log.organization_name, formatRelativeTime(log.created_at)].filter(Boolean).join(' · ')}
                      </span>
                    </li>
                  ))}
                </ul>
              )
            }
          </Loaded>
        </Panel>
      </div>
    </Page>
  );
}
