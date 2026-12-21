import { describe, it, expect, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { AppShell } from '../../components/AppShell';
import { useAuth } from '../../hooks/useAuth';

vi.mock('../../hooks/useAuth', () => ({ useAuth: vi.fn() }));
vi.mock('../../hooks/usePermissions', () => ({ usePermissions: () => ({ hasPermission: () => true }) }));
vi.mock('../../contexts/WebSocketContext', () => ({ useWebSocket: () => ({ connectionLost: false }) }));
vi.mock('../../hooks/useGuideActionable', () => ({ useGuideActionable: () => ({ actionable: false, reason: null }) }));
vi.mock('../../hooks/useRecentPageTracker', () => ({ useRecentPageTracker: () => undefined }));
vi.mock('../../components/AppSidebar', () => ({ AppSidebar: () => null }));
vi.mock('../../components/navigation/MobileNavDrawer', () => ({ MobileNavDrawer: () => null }));
vi.mock('../../components/MinimalTopBar', () => ({ MinimalTopBar: () => null }));
vi.mock('../../components/RoleOverrideBanner', () => ({ RoleOverrideBanner: () => null }));
vi.mock('../../components/record-detail/RecordSetStrip', () => ({ RecordSetStrip: () => null }));

function open(in_service: boolean | undefined, isPlatformAdmin = false) {
  vi.mocked(useAuth).mockReturnValue({
    user: { user_id: 'u1', name: 'Ada', agent_enabled: false },
    isAuthenticated: true,
    isPlatformAdmin,
    activeOrganizationId: 'org-1',
    memberships: [{ organization_id: 'org-1', name: 'Museum One', in_service }],
    hasAppAccess: () => false,
    setActiveOrganization: vi.fn(),
  } as unknown as ReturnType<typeof useAuth>);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={['/organizations/org-1/home']}>
        <Routes>
          <Route path="/organizations/:orgId/*" element={<AppShell><p>The page</p></AppShell>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe('AppShell', () => {
  it('shows the page of an organization in service', () => {
    open(true);
    expect(screen.getByText('The page')).toBeInTheDocument();
  });

  it('says that one out of service is offline, in place of the page', async () => {
    open(false);
    expect(await screen.findByRole('heading', { name: 'Museum One is offline' })).toBeInTheDocument();
    expect(screen.queryByText('The page')).not.toBeInTheDocument();
  });

  it('still opens it to a platform administrator', () => {
    open(false, true);
    expect(screen.getByText('The page')).toBeInTheDocument();
  });

  it("waits for the switch to another of the person's organizations before showing its page", async () => {
    let finish!: () => void;
    const setActiveOrganization = vi.fn(() => new Promise<void>((resolve) => { finish = resolve; }));
    const account = (activeOrganizationId: string) => vi.mocked(useAuth).mockReturnValue({
      user: { user_id: 'u1', name: 'Ada', agent_enabled: false },
      isAuthenticated: true,
      isPlatformAdmin: false,
      activeOrganizationId,
      memberships: [
        { organization_id: 'org-1', name: 'Museum One', in_service: true },
        { organization_id: 'org-2', name: 'Library Two', in_service: true },
      ],
      hasAppAccess: () => false,
      setActiveOrganization,
    } as unknown as ReturnType<typeof useAuth>);
    account('org-1');
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={['/organizations/org-2/library']}>
          <Routes>
            <Route path="/organizations/:orgId/*" element={<AppShell><p>The page</p></AppShell>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );
    expect(setActiveOrganization).toHaveBeenCalledWith('org-2');
    expect(screen.getByText('Switching organization…')).toBeInTheDocument();
    expect(screen.queryByText('The page')).not.toBeInTheDocument();

    account('org-2');
    await act(async () => finish());
    expect(screen.getByText('The page')).toBeInTheDocument();
  });
});
