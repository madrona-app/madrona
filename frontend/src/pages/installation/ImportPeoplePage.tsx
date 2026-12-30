import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { apiFetch } from '../../lib/apiClient';
import Checkbox from '../../components/Checkbox';
import { Badge, Panel, Table, type Tone } from '../../components/installation/parts';
import { message, plural } from '../../components/installation/text';
import type { Organization } from './api';
import { OrganizationPage } from './OrganizationPage';
import { MOST_AT_ONCE, readPeople, type NewPerson } from './peopleFile';

interface Imported {
  results: { created: number; skipped: number; errors: number };
  users: { email: string; status: string; reason?: string; note?: string; invitation_sent?: boolean }[];
}

const EXAMPLE = 'data:text/csv;charset=utf-8,' + encodeURIComponent('email,name,role\r\nana@example.org,Ana Silva,member\r\nsam@example.org,Sam Lee,admin\r\n');

const OUTCOMES: Record<string, { label: string; tone: Tone }> = {
  created: { label: 'Added', tone: 'good' },
  skipped: { label: 'Already there', tone: 'plain' },
  error: { label: 'Not added', tone: 'bad' },
};

function Import({ organization }: { organization: Organization }) {
  const queryClient = useQueryClient();
  const [found, setFound] = useState<{ file: string; people: NewPerson[]; problems: string[] } | null>(null);
  const [invite, setInvite] = useState(true);
  const back = `/organizations/${organization.organization_id}/people`;

  const add = useMutation({
    mutationFn: (people: NewPerson[]) =>
      apiFetch<Imported>(`/platform/organizations/${organization.organization_id}/users/bulk`, {
        method: 'POST',
        body: JSON.stringify({ users: people, send_invitations: invite }),
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['installation'] }),
  });

  const read = async (file: File | undefined) => {
    if (!file) return;
    add.reset();
    setFound({ file: file.name, ...readPeople(await file.text()) });
  };

  if (add.data) {
    const { results, users } = add.data;
    return (
      <div className="max-w-3xl space-y-4">
        <p role="status" className="text-sm text-ink">
          {plural(results.created, 'person', 'people')} added
          {results.skipped > 0 && `, ${results.skipped} already there`}
          {results.errors > 0 && `, ${results.errors} not added`}.
        </p>
        <Table caption="What happened to each" columns={[{ label: 'Email' }, { label: 'Outcome' }, { label: 'Details' }]}>
          {users.map((u, i) => {
            const outcome = OUTCOMES[u.status] ?? { label: u.status, tone: 'plain' as const };
            return (
              <tr key={`${u.email}-${i}`}>
                <td className="break-all">{u.email}</td>
                <td><Badge tone={outcome.tone}>{outcome.label}</Badge></td>
                <td className="text-archive">{u.reason ?? u.note ?? (u.invitation_sent ? 'Invited by email' : 'Not invited')}</td>
              </tr>
            );
          })}
        </Table>
        <Link to={back} className="btn-primary inline-block">Done</Link>
      </div>
    );
  }

  const people = found?.people ?? [];
  const tooMany = people.length > MOST_AT_ONCE;
  return (
    <div className="max-w-3xl space-y-4">
      <Panel
        title="The file"
        intro={
          <>
            A CSV file with an email address, a name and a role for each person. The role is member, who can look but not
            change anything, or admin. <a href={EXAMPLE} download="people.csv">Example</a>
          </>
        }
      >
        <label className="flex flex-col gap-1 text-sm text-ink">
          Choose a file
          <input type="file" accept=".csv,.tsv,.txt,text/csv" className="text-sm" onChange={(e) => read(e.target.files?.[0])} />
        </label>
        {found && found.problems.length > 0 && (
          <div role="alert" className="mt-4 rounded-institutional border border-semantic-warning/30 bg-semantic-warning/5 p-3 text-sm text-ink">
            <p className="font-medium">{plural(found.problems.length, 'line')} will be left out:</p>
            <ul className="mt-1 max-h-48 overflow-y-auto">
              {found.problems.map((p) => <li key={p}>{p}</li>)}
            </ul>
          </div>
        )}
        {found && people.length === 0 && <p role="alert" className="mt-4 text-sm text-semantic-error">There is no one in {found.file} to add.</p>}
        {tooMany && (
          <p role="alert" className="mt-4 text-sm text-semantic-error">
            {people.length.toLocaleString()} is too many at once. Split the file into parts of {MOST_AT_ONCE}.
          </p>
        )}
      </Panel>

      {people.length > 0 && !tooMany && (
        <>
          <Table caption="People to add" columns={[{ label: 'Email' }, { label: 'Name' }, { label: 'Role' }]}>
            {people.map((p) => (
              <tr key={p.email}>
                <td className="break-all">{p.email}</td>
                <td>{p.name}</td>
                <td>{p.role === 'admin' ? 'Administrator' : 'Member'}</td>
              </tr>
            ))}
          </Table>
          <label htmlFor="import-people-invite" className="flex items-start gap-2 text-sm text-ink">
            <Checkbox id="import-people-invite" className="mt-0.5" checked={invite} onChange={(e) => setInvite(e.target.checked)} />
            <span>
              Email each an invitation
              <span className="block text-xs text-archive">Someone new to Madrona needs it to choose a password. It works for 7 days.</span>
            </span>
          </label>
          {add.isError && <p role="alert" className="text-sm text-semantic-error">{message(add.error, 'They could not be added.')}</p>}
          <div className="flex gap-2">
            <button type="button" className="btn-primary" disabled={add.isPending} onClick={() => add.mutate(people)}>
              {add.isPending ? 'Adding…' : `Add ${plural(people.length, 'person', 'people')}`}
            </button>
            <Link to={back} className="btn-tertiary">Cancel</Link>
          </div>
        </>
      )}
    </div>
  );
}

export default function ImportPeoplePage() {
  return <OrganizationPage>{(organization) => <Import organization={organization} />}</OrganizationPage>;
}
