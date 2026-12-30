import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '../../lib/apiClient';
import ConfirmDialog from '../../components/ConfirmDialog';
import { Loaded, Panel } from '../../components/installation/parts';
import { message } from '../../components/installation/text';
import { useApplications, type Application, type Organization } from './api';
import { OrganizationPage } from './OrganizationPage';

function Apps({ organization }: { organization: Organization }) {
  const queryClient = useQueryClient();
  const applications = useApplications();
  const [turningOff, setTurningOff] = useState<Application | null>(null);
  const path = `/platform/organizations/${organization.organization_id}/applications`;
  const change = useMutation({
    mutationFn: ({ key, on }: { key: string; on: boolean }) =>
      on
        ? apiFetch(path, { method: 'POST', body: JSON.stringify({ application_key: key }) })
        : apiFetch(`${path}/${encodeURIComponent(key)}`, { method: 'DELETE' }),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['installation', 'organizations'] }),
  });

  return (
    <Panel title="Apps" intro="Which of Madrona's apps this organization has. Its own administrators decide who in it may use each." className="max-w-3xl">
      {change.isError && <p role="alert" className="mb-3 text-sm text-semantic-error">{message(change.error, 'That did not work.')}</p>}
      <Loaded query={applications} failed="The apps could not be loaded.">
        {(all) => (
          <ul className="divide-y divide-lichen">
            {all.map((app) => {
              const on = organization.apps.some((a) => a.key === app.key);
              const changing = change.isPending && change.variables.key === app.key;
              return (
                <li key={app.key} className="flex items-start justify-between gap-4 py-3">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-ink">{app.display_name}</p>
                    {app.description && <p className="text-xs text-archive">{app.description}</p>}
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={on}
                    aria-label={app.display_name}
                    disabled={change.isPending}
                    onClick={() => (on ? setTurningOff(app) : change.mutate({ key: app.key, on: true }))}
                    className={`relative mt-0.5 h-6 w-11 shrink-0 rounded-full border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 ${
                      on ? 'border-forest bg-forest' : 'border-archive bg-stone'
                    } ${changing ? 'opacity-50' : ''}`}
                  >
                    <span className={`absolute left-0.5 top-0.5 h-[18px] w-[18px] rounded-full transition-transform ${on ? 'translate-x-5 bg-parchment' : 'bg-archive'}`} />
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </Loaded>
      <ConfirmDialog
        isOpen={turningOff !== null}
        onClose={() => setTurningOff(null)}
        onConfirm={() => turningOff && change.mutate({ key: turningOff.key, on: false })}
        title={`Turn off ${turningOff?.display_name ?? ''}?`}
        message={`Nobody in ${organization.name} can open it, and whatever it shows on the public site goes. Its records are kept for when it's turned on again.`}
        confirmText="Turn off"
        confirmStyle="danger"
      />
    </Panel>
  );
}

export default function OrganizationAppsPage() {
  return <OrganizationPage>{(organization) => <Apps organization={organization} />}</OrganizationPage>;
}
