import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Server } from 'lucide-react';
import { apiFetch } from '../../lib/apiClient';
import ConfirmDialog from '../../components/ConfirmDialog';
import { Badge, Loaded, Page, Panel } from '../../components/installation/parts';
import { message, plural } from '../../components/installation/text';
import { useOrganizations, useServerStatus } from './api';
import { FEATURES, SERVICES, serviceDetail, serviceState } from './services';

interface ActionResult {
  message: string;
  details?: Record<string, unknown> | null;
}

function runAction(body: { action: string; organization_id?: string; confirm?: boolean }) {
  return apiFetch<ActionResult>('/admin/server-actions', { method: 'POST', body: JSON.stringify(body) });
}

const SEARCHABLE = [
  { key: 'collections', label: 'Collections' },
  { key: 'media', label: 'Media' },
  { key: 'library', label: 'Library' },
];

/** What came of it, read out when it lands. */
function Outcome({ done, error }: { done?: string; error?: string }) {
  return (
    <div role="status" className="mt-3 text-sm empty:hidden">
      {error ? <span className="text-semantic-error">{error}</span> : done && <span className="text-semantic-success">{done}</span>}
    </div>
  );
}

/** How many records the rebuild read, whichever name the app gives that. */
function indexed(details: ActionResult['details']): string {
  const n = details?.indexed ?? details?.total_indexed ?? details?.total;
  return typeof n === 'number' ? `: ${plural(n, 'record')}` : '';
}

function RebuildSearch({ on }: { on: boolean }) {
  const organizations = useOrganizations();
  const [organizationId, setOrganizationId] = useState('');
  const [app, setApp] = useState('');
  const rebuild = useMutation({ mutationFn: runAction });
  const chosen = organizations.data?.find((o) => o.organization_id === organizationId);
  const apps = SEARCHABLE.filter(({ key }) => chosen?.apps.some((a) => a.key === key));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    rebuild.mutate({ action: `reindex_${app}`, organization_id: organizationId });
  };

  return (
    <Panel
      title="Rebuild search"
      intro="For when lists or search are missing records that are there. It reads an organization's records again; nothing in them changes, and people can keep working."
    >
      {!on ? (
        <p className="text-sm text-archive">Search is turned off on this server.</p>
      ) : (
        <form onSubmit={submit} className="flex flex-wrap items-end gap-3 text-sm text-archive">
          <label className="flex flex-col gap-1">
            Organization
            <select
              required
              className="input"
              value={organizationId}
              onChange={(e) => {
                setOrganizationId(e.target.value);
                setApp('');
                rebuild.reset();
              }}
            >
              <option value="">Choose one</option>
              {organizations.data?.map((o) => (
                <option key={o.organization_id} value={o.organization_id}>{o.name}</option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            App
            <select required className="input" value={app} disabled={apps.length === 0} onChange={(e) => setApp(e.target.value)}>
              <option value="">{chosen && apps.length === 0 ? 'None with search' : 'Choose one'}</option>
              {apps.map((a) => <option key={a.key} value={a.key}>{a.label}</option>)}
            </select>
          </label>
          <button type="submit" className="btn-secondary h-10" disabled={rebuild.isPending}>
            {rebuild.isPending ? 'Rebuilding…' : 'Rebuild'}
          </button>
        </form>
      )}
      <Outcome
        done={rebuild.data && `${rebuild.data.message}${indexed(rebuild.data.details)}.`}
        error={rebuild.isError ? message(rebuild.error, 'Search could not be rebuilt.') : undefined}
      />
    </Panel>
  );
}

function ClearCache() {
  const [asking, setAsking] = useState(false);
  const clear = useMutation({ mutationFn: runAction });
  const cleared = clear.data?.details?.cleared;
  return (
    <Panel
      title="Clear cached answers"
      intro="For when the public site or a lookup shows something old. Pages of the public site, subject headings and places are looked up again when next wanted. Background jobs and sign-ins are left alone."
    >
      <button type="button" className="btn-secondary" disabled={clear.isPending} onClick={() => setAsking(true)}>
        {clear.isPending ? 'Clearing…' : 'Clear'}
      </button>
      <Outcome
        done={clear.data && `Cleared${typeof cleared === 'number' ? ` ${plural(cleared, 'answer')}` : ''}.`}
        error={clear.isError ? message(clear.error, 'They could not be cleared.') : undefined}
      />
      <ConfirmDialog
        isOpen={asking}
        onClose={() => setAsking(false)}
        onConfirm={() => clear.mutate({ action: 'clear_redis_cache', confirm: true })}
        title="Clear cached answers?"
        message="The public site and lookups are slower for a little while, for every organization."
        confirmText="Clear"
      />
    </Panel>
  );
}

export default function ServerPage() {
  const status = useServerStatus();
  const environment = status.data?.environment;
  return (
    <Page
      icon={Server}
      title="Server"
      count={environment && `Madrona ${environment.version}${environment.app_env === 'production' ? '' : ` · ${environment.app_env}`}`}
      intro="What it runs on, whether that's working, and the two things to try when a page looks wrong."
    >
      <Loaded query={status} failed="The server's state could not be read.">
        {(data) => (
          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Services" intro="Checked every half minute." className="lg:col-span-2">
              <ul className="grid gap-x-8 md:grid-cols-2">
                {SERVICES.filter(({ key }) => data.services[key]).map(({ key, label, purpose }) => {
                  const service = data.services[key];
                  const state = serviceState(key, service);
                  const detail = serviceDetail(key, service);
                  return (
                    <li key={key} className="flex items-start justify-between gap-4 border-b border-lichen py-3">
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-ink">{label}</p>
                        <p className="text-xs text-archive">{purpose}</p>
                        {detail && <p className="mt-0.5 break-words text-xs text-archive">{detail}</p>}
                      </div>
                      <Badge tone={state.tone}>{state.label}</Badge>
                    </li>
                  );
                })}
              </ul>
            </Panel>
            <RebuildSearch on={data.feature_flags.opensearch} />
            <ClearCache />
            <Panel title="Features" intro="Turned on and off in the server's settings (.env)." className="lg:col-span-2">
              <ul className="grid gap-x-8 sm:grid-cols-2 lg:grid-cols-4">
                {FEATURES.filter(({ key }) => key in data.feature_flags).map(({ key, label }) => (
                  <li key={key} className="flex items-center justify-between gap-3 py-1.5 text-sm">
                    {label}
                    <Badge tone={data.feature_flags[key] ? 'good' : 'plain'}>{data.feature_flags[key] ? 'On' : 'Off'}</Badge>
                  </li>
                ))}
              </ul>
            </Panel>
          </div>
        )}
      </Loaded>
    </Page>
  );
}
