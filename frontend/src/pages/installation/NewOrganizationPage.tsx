import { useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { Building2 } from 'lucide-react';
import { apiFetch } from '../../lib/apiClient';
import Checkbox from '../../components/Checkbox';
import { useToast } from '../../contexts/ToastContext';
import { Loaded, Page, Panel } from '../../components/installation/parts';
import { message } from '../../components/installation/text';
import { useApplications } from './api';

interface Created {
  job_id: string;
  organization_id?: string;
  welcome_email_sent?: boolean;
}

/** The address its name would give it, as the server works it out. */
function addressFrom(name: string): string {
  return name
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9\s-]/g, '')
    .replace(/[\s_]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-|-$/g, '')
    .slice(0, 50);
}

export default function NewOrganizationPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const applications = useApplications();
  const [name, setName] = useState('');
  const [slug, setSlug] = useState('');
  const [adminName, setAdminName] = useState('');
  const [adminEmail, setAdminEmail] = useState('');
  const [apps, setApps] = useState<string[]>([]);
  const [sampleRecords, setSampleRecords] = useState(false);
  const [sendEmail, setSendEmail] = useState(true);

  const create = useMutation({
    mutationFn: () =>
      apiFetch<Created>('/platform/provision', {
        method: 'POST',
        body: JSON.stringify({
          organization: { name: name.trim(), slug: slug.trim() || addressFrom(name) },
          admin: { name: adminName.trim(), email: adminEmail.trim() },
          applications: apps.map((key) => ({ key })),
          with_demo_data: sampleRecords,
          send_welcome_email: sendEmail,
        }),
      }),
    onSuccess: (made) => {
      queryClient.invalidateQueries({ queryKey: ['installation'] });
      if (made.organization_id && made.welcome_email_sent) {
        showToast({ type: 'success', title: `${name.trim()} is ready`, message: `${adminEmail.trim()} has been emailed an invitation.` });
        navigate(`/organizations/${made.organization_id}`);
      } else {
        // Still being set up, or there's a link to hand over.
        navigate(`/organizations/set-up/${made.job_id}`);
      }
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate();
  };

  const label = 'flex flex-col gap-1 text-sm text-ink';
  const hint = 'text-xs text-archive';

  return (
    <Page icon={Building2} title="New organization" back={{ to: '/organizations', label: 'Organizations' }}>
      <form onSubmit={submit} className="max-w-3xl space-y-4">
        <Panel title="The organization">
          <div className="grid gap-4 sm:grid-cols-2">
            <label className={label}>
              Name
              <input required className="input" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
            </label>
            <label className={label}>
              Short name
              <input
                className="input"
                value={slug}
                maxLength={50}
                pattern="[a-z0-9]+(-[a-z0-9]+)*"
                title="Small letters, numbers and single hyphens"
                placeholder={addressFrom(name)}
                onChange={(e) => setSlug(e.target.value)}
                aria-describedby="new-organization-slug"
              />
              <span id="new-organization-slug" className={hint}>
                In the address of its public site. Small letters, numbers and hyphens.
              </span>
            </label>
          </div>
        </Panel>

        <Panel title="Its first administrator" intro="They choose a password from the invitation, then invite everyone else.">
          <div className="grid gap-4 sm:grid-cols-2">
            <label className={label}>
              Name
              <input required className="input" value={adminName} maxLength={200} autoComplete="off" onChange={(e) => setAdminName(e.target.value)} />
            </label>
            <label className={label}>
              Email
              <input required type="email" className="input" value={adminEmail} autoComplete="off" onChange={(e) => setAdminEmail(e.target.value)} />
            </label>
          </div>
          <label htmlFor="new-organization-email" className="mt-4 flex items-start gap-2 text-sm text-ink">
            <Checkbox id="new-organization-email" className="mt-0.5" checked={sendEmail} onChange={(e) => setSendEmail(e.target.checked)} />
            <span>
              Email the invitation
              <span className={`block ${hint}`}>Without this you&apos;re given the link, to send them yourself.</span>
            </span>
          </label>
        </Panel>

        <Panel title="Apps" intro="They can be turned on and off later.">
          <Loaded query={applications} failed="The apps could not be loaded.">
            {(all) => (
              <fieldset className="grid gap-3 sm:grid-cols-2">
                <legend className="sr-only">Apps</legend>
                {all.map((app) => (
                  <label key={app.key} htmlFor={`new-organization-app-${app.key}`} className="flex items-start gap-2 text-sm text-ink">
                    <Checkbox
                      id={`new-organization-app-${app.key}`}
                      className="mt-0.5"
                      checked={apps.includes(app.key)}
                      onChange={(e) => setApps((now) => (e.target.checked ? [...now, app.key] : now.filter((k) => k !== app.key)))}
                    />
                    <span>
                      {app.display_name}
                      {app.description && <span className={`block ${hint}`}>{app.description}</span>}
                    </span>
                  </label>
                ))}
              </fieldset>
            )}
          </Loaded>
        </Panel>

        <Panel title="Sample records">
          <label htmlFor="new-organization-samples" className="flex items-start gap-2 text-sm text-ink">
            <Checkbox id="new-organization-samples" className="mt-0.5" checked={sampleRecords} onChange={(e) => setSampleRecords(e.target.checked)} />
            <span>
              Fill it with sample records, to try Madrona out
              <span className={`block ${hint}`}>
                Objects and images from museums&apos; open collections, with loans, exhibitions and conservation to match, and a
                small library if it has the Library app. It takes 5 to 15 minutes.
              </span>
            </span>
          </label>
        </Panel>

        {create.isError && (
          <p role="alert" className="text-sm text-semantic-error">{message(create.error, 'The organization could not be created.')}</p>
        )}
        <button type="submit" className="btn-primary" disabled={create.isPending}>
          {create.isPending ? 'Creating…' : 'Create organization'}
        </button>
      </form>
    </Page>
  );
}
