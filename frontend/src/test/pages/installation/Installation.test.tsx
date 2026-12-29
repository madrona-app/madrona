import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { open, sent, serve } from './server';

vi.mock('../../../lib/apiClient', async (original) => ({ ...(await original<object>()), apiFetch: vi.fn() }));
vi.mock('../../../hooks/useAuth', () => ({ useAuth: vi.fn() }));
const showToast = vi.fn();
vi.mock('../../../contexts/ToastContext', async (original) => ({ ...(await original<object>()), useToast: () => ({ showToast }) }));

beforeEach(() => {
  vi.clearAllMocks();
});

const SERVER = {
  environment: { app_env: 'production', version: '1.2.1' },
  feature_flags: { agent: true, opensearch: true, ocr: false },
  services: {
    database: { status: 'healthy' },
    celery: { status: 'healthy', details: { worker_count: 2 } },
    email: { status: 'configured', details: { provider: 'smtp' } },
    ollama: { status: 'disabled' },
  },
};

function reached(bounced: number, complaint: number) {
  return {
    last_30_days: { bounces: bounced, complaints: complaint, total_events: bounced + complaint },
    user_email_status: { active: 3, bounced, complaint, total: 3 + bounced + complaint },
  };
}

describe('overview', () => {
  const answers = {
    'GET /admin/dashboard-stats': { organizations: 2, users: 1234, storage_bytes: 0 },
    'GET /platform/errors': { total: 0, alerts_to: 1 },
    'GET /platform/provision/jobs': { items: [], total: 0 },
    'GET /email-events/stats': reached(0, 0),
    'GET /platform/audit-logs': {
      items: [
        {
          audit_log_id: 'l1', organization_id: 'org-library', organization_name: 'Riverside Library', acting_user_id: 'u',
          acting_user_email: 'ada@example.org', target_user_id: 'v', target_user_email: 'ben@example.org',
          action: 'user.invited', details: { role: 'viewer' }, created_at: new Date().toISOString(),
        },
      ],
      total: 1,
    },
    'GET /admin/server-status': SERVER,
  };

  it('says nothing needs attention when nothing does', async () => {
    serve(answers);
    open('/');
    expect(await screen.findByText('Nothing does.')).toBeInTheDocument();
    expect(screen.getByText('1,234')).toBeInTheDocument();
    expect(screen.getByText('Madrona 1.2.1')).toBeInTheDocument();
    expect(await screen.findByText('ben@example.org as viewer, by ada@example.org')).toBeInTheDocument();
  });

  it('says what does, with the way to it', async () => {
    const lately = new Date().toISOString();
    serve({
      ...answers,
      'GET /platform/errors': { total: 3, alerts_to: 0 },
      'GET /platform/provision/jobs': {
        items: [
          { job_id: 'a', error_step: 'index_search', created_at: lately },
          { job_id: 'b', error_step: 'cancelled', created_at: lately },
          { job_id: 'c', error_step: 'index_search', created_at: '2020-01-01T00:00:00Z' },
        ],
        total: 3,
      },
      'GET /email-events/stats': reached(1, 1),
      'GET /admin/server-status': { ...SERVER, services: { ...SERVER.services, celery: { status: 'no_workers' } } },
    });
    open('/');
    expect(await screen.findByRole('link', { name: 'Background jobs: none running' })).toHaveAttribute('href', '/server');
    expect(await screen.findByRole('link', { name: 'Setting up 1 organization did not finish' })).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: 'Email no longer reaches 2 people' })).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: 'No one is emailed when something breaks' })).toBeInTheDocument();
  });

  it('does not call it well when it could not look', async () => {
    serve({ ...answers, 'GET /platform/errors': new Error('No') });
    open('/');
    expect(await screen.findByText('Some of it could not be checked.')).toBeInTheDocument();
    expect(screen.queryByText('Nothing does.')).not.toBeInTheDocument();
  });
});

describe('server', () => {
  const ACTION = 'POST /admin/server-actions';

  it('says what works, and how much a rebuild read', async () => {
    serve({ 'GET /admin/server-status': SERVER, [ACTION]: { message: 'Rebuilt', details: { indexed: 42 } } });
    open('/server');
    expect(await screen.findByText('2 workers')).toBeInTheDocument();
    await screen.findByRole('option', { name: 'Riverside Library' });
    await userEvent.selectOptions(screen.getByLabelText('Organization'), 'org-library');
    await userEvent.selectOptions(screen.getByLabelText('App'), 'collections');
    await userEvent.click(screen.getByRole('button', { name: 'Rebuild' }));
    expect(await screen.findByText('Rebuilt: 42 records.')).toBeInTheDocument();
    expect(sent(ACTION)).toEqual([{ action: 'reindex_collections', organization_id: 'org-library' }]);
  });

  it('clears cached answers only after asking', async () => {
    serve({ 'GET /admin/server-status': SERVER, [ACTION]: { message: 'ok', details: { cleared: 1 } } });
    open('/server');
    await userEvent.click(await screen.findByRole('button', { name: 'Clear' }));
    expect(sent(ACTION)).toEqual([]);
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Clear' }));
    expect(await screen.findByText('Cleared 1 answer.')).toBeInTheDocument();
    expect(sent(ACTION)).toEqual([{ action: 'clear_redis_cache', confirm: true }]);
  });
});

describe('activity', () => {
  it('is every organization’s, by kind and organization', async () => {
    serve({ 'GET /platform/audit-logs': { items: [], total: 0 } });
    open('/activity');
    await userEvent.click(await screen.findByRole('button', { name: 'Signing in' }));
    await screen.findByRole('option', { name: 'Riverside Library' });
    await userEvent.selectOptions(screen.getByLabelText('Organization'), 'org-library');
    const { apiFetch } = await import('../../../lib/apiClient');
    await waitFor(() =>
      expect(apiFetch).toHaveBeenCalledWith(
        '/platform/audit-logs?limit=50&offset=0&kind=sign_in&organization_id=org-library',
        expect.anything(),
      ),
    );
  });

  it('says what changed about an organization, and names one that is gone', async () => {
    serve({
      'GET /platform/provisioning-logs': {
        items: [
          {
            id: '1', action: 'org_updated', performer_name: null, performer_email: 'ada@example.org', organization_name: 'Harbor Museum',
            details: { changes: { status: { from: 'active', to: 'suspended' }, notice: { from: null, to: { text: 'Hello', links: [] } } } },
            created_at: '2026-12-29T12:00:00Z',
          },
          { id: '2', action: 'org_deleted', performer_name: null, performer_email: null, organization_name: null, details: { organization_name: 'Old Hall' }, created_at: '2026-12-29T12:00:00Z' },
        ],
        total: 2,
      },
    });
    open('/activity/organizations');
    expect(await screen.findByText('status: active → suspended; notice: nothing → Hello')).toBeInTheDocument();
    expect(screen.getByText('Old Hall')).toBeInTheDocument();
  });

  it('writes to someone again', async () => {
    const PATCH = 'PATCH /users/u1/email-status';
    serve({
      'GET /users/email-status': (_: unknown, query: URLSearchParams) => ({
        items:
          query.get('status') === 'bounced'
            ? [{ user_id: 'u1', email: 'ben@example.org', email_status: 'bounced', status: 'active', created_at: '2026-10-05T12:00:00Z' }]
            : [],
        total: 0,
        limit: 100,
        offset: 0,
      }),
      'GET /email-events': { items: [], total: 0, limit: 50, offset: 0 },
      [PATCH]: { user_id: 'u1', email: 'ben@example.org', email_status: 'active', message: 'Saved' },
    });
    open('/activity/email');
    await userEvent.click(await screen.findByRole('button', { name: 'Write to ben@example.org again' }));
    await waitFor(() => expect(sent(PATCH)).toEqual([{ email_status: 'active' }]));
  });
});

describe('guide', () => {
  it('counts tokens by organization, and guesses at no price', async () => {
    serve({
      'GET /admin/guide-analytics': {
        summary: { total_requests: 10, total_errors: 1, total_input_tokens: 90_000, total_output_tokens: 10_000, avg_latency_ms: 2500, satisfaction_positive: 3, satisfaction_negative: 1, estimated_cost: 1.23 },
        by_org: [{ organization_id: 'org-library', organization_name: 'Riverside Library', requests: 10, input_tokens: 90_000, output_tokens: 10_000, avg_latency_ms: 2500 }],
        by_tool: [{ tool: 'search_objects', calls: 4 }],
        daily: [{ date: '2026-12-01', requests: 4 }, { date: '2026-12-04', requests: 6 }],
        top_questions: [{ question: 'When are you open?', count: 5 }],
        retrieval_misses: [{ question: 'Who made the anchor?' }, { question: null }],
      },
    });
    open('/guide');
    expect(await screen.findByText('100K')).toBeInTheDocument();
    expect(screen.getByText('75%')).toBeInTheDocument();
    expect(screen.getByText('Who made the anchor?')).toBeInTheDocument();
    expect(screen.getByText('search objects')).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/1\.23|\$/);
    // The two days nobody asked anything are days all the same.
    expect(screen.getByRole('img', { name: /Questions a day/ }).children).toHaveLength(4);
  });

  it('follows instructions of the installation’s own, or Madrona’s again', async () => {
    const PROMPTS = '/admin/system-prompts';
    serve({
      [`GET ${PROMPTS}`]: { prompts: [{ prompt_id: 'p1', persona: 'visitor', content: 'Be kind.', updated_at: '2026-12-29T12:00:00Z' }] },
      [`POST ${PROMPTS}`]: {},
      [`DELETE ${PROMPTS}/p1`]: {},
    });
    open('/guide/instructions');
    expect(await screen.findByText('Be kind.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Write your own: For staff' }));
    await userEvent.type(screen.getByLabelText('For staff: instructions'), 'Be brief.');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent(`POST ${PROMPTS}`)).toEqual([{ persona: 'staff', content: 'Be brief.' }]));

    await userEvent.click(screen.getByRole('button', { name: "Go back to Madrona's own: For visitors" }));
    await userEvent.click(await screen.findByRole('button', { name: 'Go back' }));
    await waitFor(() => expect(sent(`DELETE ${PROMPTS}/p1`)).toHaveLength(1));
  });
});

describe('permissions', () => {
  const PATH = '/platform/role-permissions';
  const matrix = {
    roles: [
      { role_id: 'r0', role_key: 'platform_admin', display_name: 'Platform Admin', is_system: true, inherits_from: ['publisher', 'viewer'] },
      { role_id: 'r1', role_key: 'publisher', display_name: 'Publisher', is_system: true, inherits_from: ['viewer'] },
      { role_id: 'r2', role_key: 'viewer', display_name: 'Viewer', is_system: true, inherits_from: [] },
      { role_id: 'r3', role_key: 'ours', display_name: 'Our own role', is_system: false, inherits_from: [] },
    ],
    scopes: [
      { scope: 'media', permissions: [{ permission_id: 'p1', permission_key: 'media.view', display_name: 'See media', description: null, roles: ['viewer'] }] },
      { scope: 'platform', permissions: [{ permission_id: 'p2', permission_key: 'platform.admin', display_name: 'Run it', description: null, roles: ['platform_admin'] }] },
    ],
  };

  beforeEach(() => serve({ 'GET /platform/permissions-matrix': matrix, [`POST ${PATH}`]: {}, [`DELETE ${PATH}`]: {} }));

  it('shows what a role has from another, which only the other can lose', async () => {
    open('/permissions');
    await userEvent.click(await screen.findByRole('button', { name: /Media/ }));
    const inherited = screen.getByRole('checkbox', { name: 'Publisher: See media, which comes with Viewer' });
    expect(inherited).toBeChecked();
    expect(inherited).toBeDisabled();
    expect(screen.queryByText('Our own role')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Viewer: See media' }));
    await waitFor(() => expect(sent(`DELETE ${PATH}`)).toEqual([{ role_id: 'r2', permission_id: 'p1' }]));
  });

  it('asks before letting another role run the installation', async () => {
    open('/permissions');
    await userEvent.type(await screen.findByLabelText('Find a permission'), 'run');
    expect(await screen.findByRole('checkbox', { name: 'Platform Admin: Run it' })).toBeDisabled();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Viewer: Run it' }));
    expect(sent(`POST ${PATH}`)).toEqual([]);
    await userEvent.click(await screen.findByRole('button', { name: 'Let it' }));
    await waitFor(() => expect(sent(`POST ${PATH}`)).toEqual([{ role_id: 'r2', permission_id: 'p2' }]));
  });
});

describe('where pages were before', () => {
  it.each([
    ['/provision-jobs/job-1', '/platform/provision/job-1'],
    ['/logs', '/platform/audit-logs?limit=50&offset=0'],
    ['/guide-analytics', '/admin/guide-analytics?days=30'],
    ['/system-prompts', '/admin/system-prompts'],
    ['/organizations/org-library/admin/users', '/platform/organizations/org-library/users'],
  ])('%s still opens the page', async (path, asks) => {
    serve({});
    open(path);
    const { apiFetch } = await import('../../../lib/apiClient');
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith(asks, expect.anything()));
  });

  it('says when there is no such page', async () => {
    serve({});
    open('/nowhere');
    expect(await screen.findByText('Page not found')).toBeInTheDocument();
  });
});
