import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { LIBRARY, MUSEUM, open, organization, sent, serve } from './server';

vi.mock('../../../lib/apiClient', async (original) => ({ ...(await original<object>()), apiFetch: vi.fn() }));
vi.mock('../../../hooks/useAuth', () => ({ useAuth: vi.fn() }));
const showToast = vi.fn();
vi.mock('../../../contexts/ToastContext', async (original) => ({ ...(await original<object>()), useToast: () => ({ showToast }) }));

beforeEach(() => {
  vi.clearAllMocks();
});

describe('organizations', () => {
  it('lists every one but the one that only holds the defaults', async () => {
    serve({});
    open('/organizations');
    expect(await screen.findByRole('link', { name: 'Harbor Museum' })).toHaveAttribute('href', '/organizations/org-museum');
    expect(screen.getByRole('link', { name: 'Riverside Library' })).toBeInTheDocument();
    expect(screen.getByText('2 organizations')).toBeInTheDocument();
    expect(screen.queryByText('System Defaults')).not.toBeInTheDocument();
  });

  it('says how full one is only when it is nearly full', async () => {
    serve({
      'GET /platform/organizations': {
        organizations: [MUSEUM, organization({ ...LIBRARY, storage: { ...LIBRARY.storage, limit_gb: 10, usage_percent: 92.4 } })],
      },
    });
    open('/organizations');
    expect(await screen.findByText('92% of 10 GB')).toBeInTheDocument();
    expect(screen.queryByText(/of 10,240 GB/)).not.toBeInTheDocument();
  });

  it('says so when they cannot be loaded, and tries again', async () => {
    serve({ 'GET /platform/organizations': new Error('The server is away') });
    open('/organizations');
    expect(await screen.findByText('The server is away')).toBeInTheDocument();
    serve({});
    await userEvent.click(screen.getByRole('button', { name: /try again|retry/i }));
    expect(await screen.findByRole('link', { name: 'Harbor Museum' })).toBeInTheDocument();
  });
});

describe('an organization', () => {
  const path = '/organizations/org-library';
  const PUT = 'PUT /platform/organizations/org-library';

  it('saves only what was changed', async () => {
    serve({ [PUT]: { ok: true } });
    open(path);
    const name = await screen.findByLabelText('Name');
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    await userEvent.clear(name);
    await userEvent.type(name, 'Riverside Public Library');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(showToast).toHaveBeenCalled());
    expect(sent(PUT)).toEqual([{ name: 'Riverside Public Library' }]);
    expect(sent(`${PUT}/storage`)).toEqual([]);
  });

  it('puts a notice up, and takes it down', async () => {
    const text = 'Offline on Saturday';
    serve({ [PUT]: { ok: true } });
    const { unmount } = open(path);
    await userEvent.type(await screen.findByLabelText('Text'), text);
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent(PUT)).toEqual([{ notice: { text, links: [] } }]));
    unmount();

    vi.clearAllMocks();
    serve({ [PUT]: { ok: true }, 'GET /platform/organizations': { organizations: [{ ...LIBRARY, notice: { text, links: [] } }] } });
    open(path);
    await userEvent.clear(await screen.findByLabelText('Text'));
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent(PUT)).toEqual([{ notice: null }]));
  });

  it('sets the storage limit, and an empty one back to the usual', async () => {
    serve({ [`${PUT}/storage`]: { ok: true } });
    open(path);
    const limit = await screen.findByLabelText(/Limit in GB/);
    await userEvent.clear(limit);
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent(`${PUT}/storage`)).toEqual([{ storage_limit_gb: null }]));
    expect(sent(PUT)).toEqual([]);
  });

  it('warns whoever would shut themselves out', async () => {
    serve({});
    open('/organizations/org-museum');
    await userEvent.selectOptions(await screen.findByLabelText(/Status/), 'suspended');
    expect(screen.getByText(/you would be shut out of it too/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Delete this organization' })).toBeDisabled();
  });

  it('is deleted only once its name is typed', async () => {
    const DELETE = 'DELETE /platform/organizations/org-library';
    serve({ [DELETE]: { ok: true } });
    open(path);
    await userEvent.click(await screen.findByRole('button', { name: 'Delete this organization' }));
    const go = await screen.findByRole('button', { name: 'Delete for good' });
    expect(go).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/Type its name/), 'Riverside Library');
    await userEvent.click(go);
    await waitFor(() => expect(sent(DELETE)).toHaveLength(1));
    expect(await screen.findByRole('heading', { name: 'Organizations' })).toBeInTheDocument();
  });

  it('says when there is no such one', async () => {
    serve({});
    open('/organizations/org-gone');
    expect(await screen.findByText('There is no such organization')).toBeInTheDocument();
  });
});

describe("an organization's apps", () => {
  const APPS = '/platform/organizations/org-library/applications';

  it('are turned on at once, and off after asking', async () => {
    serve({ [`POST ${APPS}`]: {}, [`DELETE ${APPS}/collections`]: {} });
    open('/organizations/org-library/apps');
    const library = await screen.findByRole('switch', { name: 'Library' });
    expect(library).not.toBeChecked();
    await userEvent.click(library);
    await waitFor(() => expect(sent(`POST ${APPS}`)).toEqual([{ application_key: 'library' }]));

    const collections = screen.getByRole('switch', { name: 'Collections' });
    expect(collections).toBeChecked();
    await waitFor(() => expect(collections).toBeEnabled());
    await userEvent.click(collections);
    expect(sent(`DELETE ${APPS}/collections`)).toHaveLength(0);
    await userEvent.click(await screen.findByRole('button', { name: 'Turn off' }));
    await waitFor(() => expect(sent(`DELETE ${APPS}/collections`)).toHaveLength(1));
  });
});

describe("an organization's people", () => {
  it('are listed with who runs the installation', async () => {
    serve({
      'GET /platform/organizations/org-library/users': {
        users: [
          { user_id: 'u1', email: 'ada@example.org', name: 'Ada', role: 'Administrator', status: 'active', user_status: 'active', is_platform_admin: true, created_at: '2026-10-05T12:00:00Z' },
          { user_id: 'u2', email: 'ben@example.org', name: null, role: 'Viewer', status: 'active', user_status: 'invited', is_platform_admin: false, created_at: null },
          { user_id: 'u3', email: 'cy@example.org', name: 'Cy', role: null, status: 'inactive', user_status: 'active', is_platform_admin: false, created_at: null },
        ],
      },
    });
    open('/organizations/org-library/people');
    const rows = within(await screen.findByRole('table')).getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent(/Ada.*Runs this installation.*Can sign in/);
    expect(rows[1]).toHaveTextContent(/ben@example.org.*Viewer.*Invited/);
    expect(rows[2]).toHaveTextContent(/Cy.*Access ended/);
  });

  it('are added from a file, leaving out the lines that will not do', async () => {
    const BULK = 'POST /platform/organizations/org-library/users/bulk';
    serve({
      [BULK]: {
        results: { created: 1, skipped: 1, errors: 0 },
        users: [
          { email: 'ana@example.org', status: 'created', invitation_sent: true },
          { email: 'sam@example.org', status: 'skipped', reason: 'Already in this organization' },
        ],
      },
    });
    open('/organizations/org-library/people/import');
    const rows = 'email,name,role\r\nana@example.org,"Silva, Ana",member\r\nsam@example.org,Sam Lee,admin\r\nnobody,No One,member\r\n';
    // jsdom's files can't be read as text.
    const file = Object.assign(new File([rows], 'people.csv', { type: 'text/csv' }), { text: async () => rows });
    await userEvent.upload(await screen.findByLabelText(/Choose a file/), file);
    expect(await screen.findByText('Line 4: “nobody” is not an email address')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Add 2 people' }));
    expect(await screen.findByText('1 person added, 1 already there.')).toBeInTheDocument();
    expect(sent(BULK)).toEqual([
      {
        users: [
          { email: 'ana@example.org', name: 'Silva, Ana', role: 'member' },
          { email: 'sam@example.org', name: 'Sam Lee', role: 'admin' },
        ],
        send_invitations: true,
      },
    ]);
  });
});

describe('a new organization', () => {
  const POST = 'POST /platform/provision';

  async function fill() {
    const [organizationName, adminName] = await screen.findAllByLabelText('Name');
    await userEvent.type(organizationName, 'Hill & Dale Archive');
    await userEvent.type(adminName, 'Ana Silva');
    await userEvent.type(screen.getByLabelText('Email'), 'ana@example.org');
    await userEvent.click(await screen.findByLabelText(/^Library/));
    await userEvent.click(screen.getByRole('button', { name: 'Create organization' }));
  }

  it('is asked for with the address its name gives it', async () => {
    serve({ [POST]: { job_id: 'job-1', organization_id: 'org-library', welcome_email_sent: true } });
    open('/organizations/new');
    await fill();
    expect(await screen.findByRole('heading', { name: 'Riverside Library' })).toBeInTheDocument();
    expect(sent(POST)).toEqual([
      {
        organization: { name: 'Hill & Dale Archive', slug: 'hill-dale-archive' },
        admin: { name: 'Ana Silva', email: 'ana@example.org' },
        applications: [{ key: 'library' }],
        with_demo_data: false,
        send_welcome_email: true,
      },
    ]);
  });

  it('gives the link to hand over when no email went', async () => {
    serve({
      [POST]: { job_id: 'job-1', organization_id: 'org-library', welcome_email_sent: false },
      'GET /platform/provision/job-1': {
        job_id: 'job-1', status: 'completed', organization_id: 'org-library', organization_slug: 'hill-dale-archive',
        admin_status: 'invited', error_message: null, error_step: null, created_at: '2026-12-29T12:00:00Z',
        steps: {
          create_admin_user: { result: { invitation_token: 'a+token' } },
          send_welcome_email: { result: { email_sent: false } },
        },
        timeline: [{ step: 'create_organization', status: 'completed', duration_ms: 1200, error: null }],
      },
    });
    open('/organizations/new');
    await fill();
    expect(await screen.findByLabelText('Invitation link')).toHaveValue(`${window.location.origin}/activate?token=a%2Btoken`);
  });

  it('says what is wrong and keeps what was typed', async () => {
    serve({ [POST]: new Error('That short name is taken') });
    open('/organizations/new');
    await fill();
    expect(await screen.findByRole('alert')).toHaveTextContent('That short name is taken');
    expect(screen.getByLabelText('Email')).toHaveValue('ana@example.org');
  });
});

describe('one being set up', () => {
  const job = {
    job_id: 'job-1', status: 'failed', organization_id: null, organization_slug: 'hill', admin_status: null,
    error_message: 'Out of space', error_step: 'seed_library', steps: {}, created_at: '2026-12-29T12:00:00Z',
    timeline: [
      { step: 'create_organization', status: 'completed', duration_ms: 1200, error: null },
      { step: 'seed_library', status: 'failed', duration_ms: 90_000, error: 'Out of space' },
      { step: 'index_search', status: 'pending', duration_ms: null, error: null },
    ],
  };
  const GET = 'GET /platform/provision/job-1';

  it('says where it stopped, and carries on from there', async () => {
    serve({ [GET]: job, 'PUT /platform/provision/job-1/retry': {} });
    open('/organizations/set-up/job-1');
    expect(await screen.findByText('It stopped at “Sample library”.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Carry on from there' }));
    await waitFor(() => expect(sent('PUT /platform/provision/job-1/retry')).toHaveLength(1));
  });

  it('does a step again only after asking', async () => {
    const RERUN = 'POST /platform/provision/job-1/steps/create_organization/rerun';
    serve({ [GET]: job, [RERUN]: {} });
    open('/organizations/set-up/job-1');
    await userEvent.click(await screen.findByRole('button', { name: 'Do again from “Create the organization”' }));
    expect(sent(RERUN)).toHaveLength(0);
    await userEvent.click(await screen.findByRole('button', { name: 'Do again' }));
    await waitFor(() => expect(sent(RERUN)).toHaveLength(1));
  });

  it('is found by how far it got', async () => {
    serve({
      'GET /platform/provision/jobs': (_: unknown, query: URLSearchParams) => ({
        items: query.get('status') === 'failed' ? [job] : [],
        total: 0,
      }),
    });
    open('/organizations/set-up');
    expect(await screen.findByText('None')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Stopped' }));
    expect(await screen.findByRole('link', { name: 'hill' })).toHaveAttribute('href', '/organizations/set-up/job-1');
    expect(screen.getByText('Stopped by a problem')).toBeInTheDocument();
  });
});
