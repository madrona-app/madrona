/**
 * The organization's single sign-on settings page: the service, its
 * domains (shown by a TXT record), people waiting for access, and links.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import SingleSignOnPage from '../../pages/admin/SingleSignOnPage';
import * as apiClient from '../../lib/apiClient';
import * as useAuthHook from '../../hooks/useAuth';
import { checkA11y } from '../a11y';

vi.mock('../../hooks/useAuth', () => ({ useAuth: vi.fn() }));
vi.mock('../../lib/apiClient', () => {
  class ApiError extends Error {
    status: number;
    code?: string;
    constructor(message: string, status: number, code?: string) {
      super(message);
      this.status = status;
      this.code = code;
    }
  }
  return {
    API_BASE_URL: '/api',
    apiFetch: vi.fn(),
    ApiError,
    getFriendlyErrorMessage: (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong'),
  };
});

const mockApiFetch = vi.mocked(apiClient.apiFetch);
const MockApiError = apiClient.ApiError as unknown as new (m: string, s: number, c?: string) => Error;
const ORG = 'org-1';
const BASE = `/organizations/${ORG}/sso`;

const settings = () => ({
  redirect_uri: 'https://madrona.example.org/api/auth/sso/callback',
  config: {
    provider: 'oidc', enabled: true, label: 'A sign-in', issuer: 'https://idp.example.org', client_id: 'madrona',
    has_client_secret: true, auto_provision_users: false, require_sso: false, break_glass_user_id: null,
  },
  domains: [
    { domain_id: 'd-1', domain: 'a.example.org', verified_at: '2026-12-01T10:00:00Z', verified_how: 'dns',
      txt_name: '_madrona-verification.a.example.org', txt_value: 'madrona-domain-verification=aaa' },
    { domain_id: 'd-2', domain: 'branch.example.org', verified_at: null, verified_how: null,
      txt_name: '_madrona-verification.branch.example.org', txt_value: 'madrona-domain-verification=bbb' },
  ],
  waiting: 1,
  members: [
    { user_id: 'u-admin', email: 'admin@a.example.org', name: 'Admin' },
    { user_id: 'u-ada', email: 'ada@a.example.org', name: null },
  ],
});

type Call = { path: string; method: string; body?: unknown };

function serve(overrides: Record<string, (body: unknown) => unknown> = {}) {
  const calls: Call[] = [];
  mockApiFetch.mockImplementation(async (path: string, init?: { method?: string; body?: string }) => {
    const method = init?.method ?? 'GET';
    const body = init?.body ? JSON.parse(init.body) : undefined;
    calls.push({ path, method, body });
    const key = `${method} ${path}`;
    if (overrides[key]) return overrides[key](body);
    if (key === `GET ${BASE}`) return settings();
    if (key === `GET ${BASE}/requests`) {
      return {
        requests: [{ request_id: 'r-1', requested_at: '2026-12-04T09:00:00Z', user_id: 'u-bo', email: 'bo@a.example.org', name: 'Bo' }],
        roles: [{ role_id: 'role-staff', display_name: 'Staff' }, { role_id: 'role-admin', display_name: 'Admin' }],
      };
    }
    if (key === `GET ${BASE}/identities`) {
      return { identities: [{ identity_id: 'i-1', linked_at: '2026-12-02T09:00:00Z', last_used_at: null,
                              user_id: 'u-ada', email: 'ada@a.example.org', name: null }] };
    }
    if (key === `PUT ${BASE}`) return { ...settings(), config: { ...settings().config, ...(body as object) }, sessions_ended: 2 };
    return {};
  });
  return calls;
}

function setPermissions(permissions: string[]) {
  vi.mocked(useAuthHook.useAuth).mockReturnValue({ user: { user_id: 'u-admin', permissions } } as never);
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/organizations/${ORG}/admin/single-sign-on`]}>
        <Routes>
          <Route path="/organizations/:orgId/admin/single-sign-on" element={<SingleSignOnPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const section = (name: RegExp) => screen.getByRole('region', { name });

describe('SingleSignOnPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setPermissions(['org.manage_settings', 'org.users.create']);
  });

  it('shows the service, the domains, who is waiting and who is linked', async () => {
    serve();
    const { container } = renderPage();
    expect(await screen.findByDisplayValue('A sign-in')).toBeInTheDocument();
    expect(screen.getByText('https://madrona.example.org/api/auth/sso/callback')).toBeInTheDocument();
    expect(screen.getByText('One is kept, encrypted. Enter a new one to replace it.')).toBeInTheDocument();
    const domains = section(/email domains/i);
    expect(within(domains).getByText(/^Shown /)).toBeInTheDocument();
    expect(within(domains).getByText('Not shown yet')).toBeInTheDocument();
    expect(within(domains).getByText('_madrona-verification.branch.example.org')).toBeInTheDocument();
    expect(within(domains).getByText('madrona-domain-verification=bbb')).toBeInTheDocument();
    expect(within(domains).queryByText('madrona-domain-verification=aaa')).not.toBeInTheDocument();
    expect(await screen.findByText('Bo (bo@a.example.org)')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Waiting for access (1)' })).toBeInTheDocument();
    expect(await screen.findByRole('cell', { name: 'ada@a.example.org' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('saves the settings, keeping the secret unless one is given or removed', async () => {
    const calls = serve();
    renderPage();
    await screen.findByDisplayValue('A sign-in');
    fireEvent.change(screen.getByLabelText('Name staff know it by'), { target: { value: 'Library sign-in' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save single sign-on' }));
    await screen.findByText(/Saved\. Staff can sign in with Library sign-in\. 2 password sessions ended\./);
    const put = calls.find((c) => c.method === 'PUT')!;
    expect(put.body).toEqual({
      enabled: true, label: 'Library sign-in', issuer: 'https://idp.example.org', client_id: 'madrona',
      auto_provision_users: false, require_sso: false, break_glass_user_id: null,
    });

    fireEvent.change(screen.getByLabelText('Client secret (optional)'), { target: { value: 'n3w' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save single sign-on' }));
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(2));
    expect(calls.filter((c) => c.method === 'PUT')[1].body).toMatchObject({ client_secret: 'n3w' });

    fireEvent.click(screen.getByLabelText('Remove the kept secret'));
    fireEvent.click(screen.getByRole('button', { name: 'Save single sign-on' }));
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(3));
    expect(calls.filter((c) => c.method === 'PUT')[2].body).toMatchObject({ client_secret: '' });
  });

  it('won’t turn it on half-filled, or require it without someone who keeps a password', async () => {
    const calls = serve();
    renderPage();
    await screen.findByDisplayValue('A sign-in');
    fireEvent.change(screen.getByLabelText('Client ID'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save single sign-on' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/before turning it on/);
    fireEvent.change(screen.getByLabelText('Client ID'), { target: { value: 'madrona' } });

    fireEvent.click(screen.getByLabelText(/must use it/));
    fireEvent.click(screen.getByRole('button', { name: 'Save single sign-on' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/always sign in with a password/);
    expect(calls.some((c) => c.method === 'PUT')).toBe(false);

    fireEvent.change(screen.getByLabelText('Who can always sign in with a password'), { target: { value: 'u-admin' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save single sign-on' }));
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    expect(calls.find((c) => c.method === 'PUT')!.body).toMatchObject({ require_sso: true, break_glass_user_id: 'u-admin' });
  });

  it('says what the server refused', async () => {
    serve({ [`PUT ${BASE}`]: () => { throw new MockApiError('The sign-in service’s address starts with https://.', 422, 'validation_error'); } });
    renderPage();
    await screen.findByDisplayValue('A sign-in');
    fireEvent.click(screen.getByRole('button', { name: 'Save single sign-on' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('starts with https://');
  });

  it('checks the service answers', async () => {
    const calls = serve({ [`POST ${BASE}/check`]: () => ({ ok: true, message: 'The service answered.' }) });
    renderPage();
    await screen.findByDisplayValue('A sign-in');
    fireEvent.click(screen.getByRole('button', { name: 'Check the service answers' }));
    expect(await screen.findByText('The service answered.')).toBeInTheDocument();
    expect(calls.find((c) => c.path === `${BASE}/check`)!.body).toEqual({ issuer: 'https://idp.example.org' });
  });

  it('adds, checks and removes domains', async () => {
    const calls = serve({
      [`POST ${BASE}/domains`]: () => ({ domain_id: 'd-3', domain: 'new.example.org', verified_at: null, verified_how: null,
                                          txt_name: 'x', txt_value: 'y' }),
      [`POST ${BASE}/domains/d-2/verify`]: () => ({ ...settings().domains[1], verified_at: '2026-12-05T00:00:00Z', sessions_ended: 0 }),
    });
    renderPage();
    await screen.findByDisplayValue('A sign-in');
    fireEvent.change(screen.getByLabelText('Add a domain'), { target: { value: 'new.example.org' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(await screen.findByText(/Added new\.example\.org\. Publish its TXT record/)).toBeInTheDocument();
    expect(calls.find((c) => c.path === `${BASE}/domains`)!.body).toEqual({ domain: 'new.example.org' });

    fireEvent.click(screen.getByRole('button', { name: 'Check the TXT record for branch.example.org' }));
    expect(await screen.findByText('branch.example.org is shown to be the organization’s.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Remove a.example.org' }));
    await waitFor(() => expect(calls.some((c) => c.method === 'DELETE' && c.path === `${BASE}/domains/d-1`)).toBe(true));
  });

  it('approves someone with a role, or declines', async () => {
    const calls = serve();
    renderPage();
    const approve = await screen.findByRole('button', { name: 'Approve Bo (bo@a.example.org)' });
    expect(approve).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Role for Bo (bo@a.example.org)'), { target: { value: 'role-staff' } });
    fireEvent.click(approve);
    expect(await screen.findByText('Bo (bo@a.example.org) is now a member.')).toBeInTheDocument();
    expect(calls.find((c) => c.path === `${BASE}/requests/r-1/approve`)!.body).toEqual({ role_id: 'role-staff' });

    fireEvent.click(screen.getByRole('button', { name: 'Decline Bo (bo@a.example.org)' }));
    await waitFor(() => expect(calls.some((c) => c.path === `${BASE}/requests/r-1/decline`)).toBe(true));
  });

  it('without adding people, shows who waits but not the decisions', async () => {
    setPermissions(['org.manage_settings']);
    serve();
    renderPage();
    expect(await screen.findByText('Bo (bo@a.example.org)')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Approve/ })).not.toBeInTheDocument();
    expect(screen.getByText('Approving people requires permission to add users.')).toBeInTheDocument();
  });

  it('unlinks an account', async () => {
    const calls = serve({ [`DELETE ${BASE}/identities/i-1`]: () => ({ unlinked: true, sessions_ended: 1 }) });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Unlink ada@a.example.org' }));
    expect(await screen.findByText('Unlinked ada@a.example.org. Their sessions from the service ended.')).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'DELETE' && c.path === `${BASE}/identities/i-1`)).toBe(true);
  });

  it('says who sets it up when the settings aren’t theirs to see', async () => {
    setPermissions([]);
    serve({ [`GET ${BASE}`]: () => { throw new MockApiError('Forbidden', 403); } });
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent(/set up by people who manage the organization’s settings/);
  });
});
