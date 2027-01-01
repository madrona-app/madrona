import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { AlertCircle, Building2, CheckCircle2, Circle, Loader2 } from 'lucide-react';
import { apiFetch } from '../../lib/apiClient';
import { formatDateTime } from '@/lib/formatters';
import ConfirmDialog from '../../components/ConfirmDialog';
import { Badge, Loaded, Page, Panel } from '../../components/installation/parts';
import { message } from '../../components/installation/text';
import { jobState, stepLabel } from './setup';

interface Step {
  step: string;
  status: string;
  duration_ms: number | null;
  error: string | null;
}

interface Job {
  job_id: string;
  status: string;
  organization_id: string | null;
  organization_slug: string | null;
  /** "invited" until they choose a password, then "active". */
  admin_status: string | null;
  error_message: string | null;
  error_step: string | null;
  steps: Record<string, { result?: Record<string, unknown> | null }> | null;
  timeline: Step[];
  created_at: string | null;
}

const ICONS: Record<string, { icon: typeof Circle; label: string; className: string }> = {
  completed: { icon: CheckCircle2, label: 'Done', className: 'text-semantic-success' },
  running: { icon: Loader2, label: 'Under way', className: 'text-bark animate-spin' },
  failed: { icon: AlertCircle, label: 'Stopped', className: 'text-semantic-error' },
  pending: { icon: Circle, label: 'Not started', className: 'text-archive' },
};

function took(ms: number | null): string {
  if (!ms || ms < 1000) return '';
  return ms < 60_000 ? `${Math.round(ms / 1000)} s` : `${Math.round(ms / 60_000)} min`;
}

/** Whether the administrator was reached, and the link itself for when they weren't. */
function Invitation({ job }: { job: Job }) {
  const [copied, setCopied] = useState(false);
  const again = useMutation({
    mutationFn: () => apiFetch<{ message: string }>(`/platform/provision/${job.job_id}/resend-invite`, { method: 'POST' }),
  });
  const token = job.steps?.create_admin_user?.result?.invitation_token;
  const emailed = job.steps?.send_welcome_email?.result?.email_sent === true;
  const link = typeof token === 'string' && token ? `${window.location.origin}/activate?token=${encodeURIComponent(token)}` : null;

  if (job.admin_status === 'active') {
    return <Panel title="Invitation"><p className="text-sm text-ink">Its administrator has an account and can sign in.</p></Panel>;
  }
  return (
    <Panel
      title="Invitation"
      intro={emailed ? 'Emailed. Its administrator has not chosen a password yet.' : 'No email was sent. Give its administrator this link, which lets them choose a password.'}
    >
      {!emailed && link && (
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <input readOnly className="input min-w-0 flex-1 font-mono text-xs" value={link} aria-label="Invitation link" onFocus={(e) => e.target.select()} />
          <button
            type="button"
            className="btn-secondary"
            onClick={() => navigator.clipboard.writeText(link).then(() => setCopied(true), () => setCopied(false))}
          >
            {copied ? 'Copied' : 'Copy'}
          </button>
        </div>
      )}
      <button type="button" className="btn-tertiary" disabled={again.isPending} onClick={() => again.mutate()}>
        {emailed ? 'Email it again' : 'Email it'}
      </button>
      <div role="status" className="mt-2 text-sm text-archive empty:hidden">
        {again.isError ? message(again.error, 'It could not be sent.') : again.data?.message}
      </div>
    </Panel>
  );
}

export default function SetupJobPage() {
  const { jobId = '' } = useParams<{ jobId: string }>();
  const queryClient = useQueryClient();
  const key = ['installation', 'set-up-job', jobId];
  const [asking, setAsking] = useState<'cancel' | { step: string } | null>(null);

  const job = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => apiFetch<Job>(`/platform/provision/${encodeURIComponent(jobId)}`, { signal }),
    refetchInterval: (q) => (q.state.data && ['completed', 'failed'].includes(q.state.data.status) ? false : 3000),
  });
  const act = useMutation({
    mutationFn: (what: 'retry' | 'cancel' | { step: string }) => {
      const job = `/platform/provision/${encodeURIComponent(jobId)}`;
      if (what === 'retry') return apiFetch(`${job}/retry`, { method: 'PUT' });
      if (what === 'cancel') return apiFetch(`${job}/cancel`, { method: 'POST' });
      return apiFetch(`${job}/steps/${encodeURIComponent(what.step)}/rerun`, { method: 'POST' });
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['installation'] }),
  });

  return (
    <Page
      icon={Building2}
      title={job.data?.organization_slug ?? 'Setting up'}
      count={job.data?.created_at && `Started ${formatDateTime(job.data.created_at)}`}
      back={{ to: '/organizations/set-up', label: 'Being set up' }}
      action={
        job.data?.status === 'completed' &&
        job.data.organization_id && <Link to={`/organizations/${job.data.organization_id}`} className="btn-primary">Open the organization</Link>
      }
    >
      <Loaded query={job} failed="This could not be loaded.">
        {(data) => {
          const state = jobState(data);
          const over = data.status === 'completed' || data.status === 'failed';
          const cancelled = data.error_step === 'cancelled';
          const steps = data.timeline.filter((s) => !data.steps?.[s.step]?.result?.skipped);
          return (
            <div className="max-w-3xl space-y-4">
              <Panel title="How far it got" action={<Badge tone={state.tone}>{state.label}</Badge>}>
                {data.status === 'failed' && (
                  <div className="mb-3 rounded-institutional border border-semantic-error/20 bg-semantic-error/5 p-3 text-sm">
                    <p className="font-medium text-ink">
                      {cancelled ? 'Someone cancelled it.' : `It stopped at “${stepLabel(data.error_step ?? '')}”.`}
                    </p>
                    {!cancelled && data.error_message && <p className="mt-1 break-words text-ink">{data.error_message}</p>}
                    <button
                      type="button"
                      className="btn-primary mt-3"
                      disabled={act.isPending}
                      onClick={() => act.mutate('retry')}
                    >
                      {act.isPending ? 'Starting…' : 'Carry on from there'}
                    </button>
                  </div>
                )}
                {act.isError && <p role="alert" className="mb-3 text-sm text-semantic-error">{message(act.error, 'That did not work.')}</p>}
                <ol className="divide-y divide-lichen">
                  {steps.map((s) => {
                    const { icon: Icon, label, className } = ICONS[s.status] ?? ICONS.pending;
                    return (
                      <li key={s.step} className="flex items-start gap-3 py-2 text-sm">
                        <Icon size={18} className={`mt-0.5 shrink-0 ${className}`} aria-hidden="true" />
                        <span className="min-w-0 flex-1">
                          {stepLabel(s.step)}
                          <span className="sr-only">: {label}</span>
                          {s.error && <span className="block break-words text-xs text-semantic-error">{s.error}</span>}
                        </span>
                        <span className="text-xs text-archive">{took(s.duration_ms)}</span>
                        {over && s.status !== 'pending' && (
                          <button
                            type="button"
                            className="text-xs text-bark hover:text-copper-dark"
                            disabled={act.isPending}
                            aria-label={`Do again from “${stepLabel(s.step)}”`}
                            onClick={() => setAsking({ step: s.step })}
                          >
                            Do again from here
                          </button>
                        )}
                      </li>
                    );
                  })}
                </ol>
                {!over && (
                  <button type="button" className="btn-tertiary mt-3" disabled={act.isPending} onClick={() => setAsking('cancel')}>
                    Cancel
                  </button>
                )}
              </Panel>
              {data.admin_status && data.status === 'completed' && <Invitation job={data} />}
            </div>
          );
        }}
      </Loaded>
      <ConfirmDialog
        isOpen={asking !== null}
        onClose={() => setAsking(null)}
        onConfirm={() => asking && act.mutate(asking)}
        title={asking === 'cancel' ? 'Stop setting it up?' : 'Do it again from here?'}
        message={
          asking === 'cancel'
            ? 'It stops when the step under way ends, which can take several minutes for sample objects. You can carry on later.'
            : 'This step and every one after it are done again. Records already there are kept, and not added twice.'
        }
        confirmText={asking === 'cancel' ? 'Stop' : 'Do again'}
        cancelText="Leave it"
        confirmStyle={asking === 'cancel' ? 'danger' : 'primary'}
      />
    </Page>
  );
}
