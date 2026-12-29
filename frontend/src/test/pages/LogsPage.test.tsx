import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LogsPage from '../../pages/admin/LogsPage';
import { useAuth } from '../../hooks/useAuth';
import { apiFetch } from '../../lib/apiClient';

vi.mock('../../hooks/useAuth', () => ({ useAuth: vi.fn() }));
vi.mock('../../lib/apiClient', () => ({ apiFetch: vi.fn() }));

const mockApiFetch = vi.mocked(apiFetch);

function log(over: object) {
  return {
    audit_log_id: Math.random().toString(), organization_id: 'org-1', acting_user_id: 'u1', acting_user_email: 'ada@example.org',
    target_user_id: null, target_user_email: null, action: 'auth.login_success', details: {}, created_at: '2026-12-29T12:00:00Z',
    ...over,
  };
}

function renderPage(permissions: string[], isPlatformAdmin = false) {
  vi.mocked(useAuth).mockReturnValue({
    user: { user_id: 'u1', permissions },
    applications: [{ key: 'collections', enabled: true, status: 'active' }],
    isPlatformAdmin,
  } as unknown as ReturnType<typeof useAuth>);
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/organizations/org-1/admin/logs']}>
        <Routes>
          <Route path="/organizations/:orgId/admin/logs" element={<LogsPage />} />
          <Route path="*" element={<div>Somewhere else</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('LogsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockApiFetch.mockResolvedValue({ items: [], total: 0 });
  });

  it('is not for someone who may not see it', () => {
    renderPage([]);
    expect(screen.getByText('Somewhere else')).toBeInTheDocument();
    expect(mockApiFetch).not.toHaveBeenCalled();
  });

  it.each([[['org.view_audit_logs'], false], [[], true]])('opens for %j, running the installation: %s', async (permissions, admin) => {
    renderPage(permissions, admin);
    expect(await screen.findByRole('heading', { name: 'Access Log' })).toBeInTheDocument();
    expect(mockApiFetch).toHaveBeenCalledWith('/organizations/org-1/audit-logs?limit=50&offset=0', expect.anything());
  });

  it('says what happened in words', async () => {
    mockApiFetch.mockResolvedValue({
      items: [
        log({ action: 'user.role_changed', target_user_email: 'ben@example.org', details: { old_role: 'viewer', new_role: 'registrar' } }),
        log({ action: 'auth.login_failure', acting_user_id: null, acting_user_email: null, details: { email: 'cy@example.org', reason: 'invalid_credentials' } }),
        log({ action: 'ops.password_reset', acting_user_id: null, acting_user_email: null, target_user_email: 'ben@example.org' }),
        log({ action: 'something.new' }),
      ],
      total: 4,
    });
    renderPage(['org.view_audit_logs']);
    const rows = within(await screen.findByRole('table')).getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent(/Role changed.*ada@example.org.*ben@example.org: viewer → registrar/);
    expect(rows[1]).toHaveTextContent(/Sign-in failed.*cy@example.org.*wrong email or password/);
    expect(rows[2]).toHaveTextContent(/Password reset from the command line.*Command line.*ben@example.org/);
    expect(rows[3]).toHaveTextContent(/Something new/);
    expect(screen.queryByRole('columnheader', { name: 'Organization' })).not.toBeInTheDocument();
  });

  it('goes back to the first page when what is asked for changes', async () => {
    mockApiFetch.mockResolvedValue({ items: [log({})], total: 120 });
    renderPage(['org.view_audit_logs']);
    await userEvent.click(await screen.findByRole('button', { name: 'Next' }));
    await waitFor(() => expect(mockApiFetch).toHaveBeenLastCalledWith('/organizations/org-1/audit-logs?limit=50&offset=50', expect.anything()));
    await userEvent.click(screen.getByRole('button', { name: 'Access and roles' }));
    await waitFor(() =>
      expect(mockApiFetch).toHaveBeenLastCalledWith('/organizations/org-1/audit-logs?limit=50&offset=0&kind=people', expect.anything()),
    );
  });

  it('says so when it cannot be loaded', async () => {
    mockApiFetch.mockRejectedValue(new Error('The server is away'));
    renderPage(['org.view_audit_logs']);
    expect(await screen.findByText('The server is away')).toBeInTheDocument();
  });
});
