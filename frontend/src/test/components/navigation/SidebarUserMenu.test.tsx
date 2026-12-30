import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { SidebarUserMenu } from '../../../components/navigation/SidebarUserMenu';
import { useAuth } from '../../../hooks/useAuth';

vi.mock('../../../hooks/useAuth', () => ({ useAuth: vi.fn() }));
vi.mock('../../../contexts/SidebarContext', () => ({ useSidebar: () => ({ isCollapsed: false }) }));
vi.mock('../../../contexts/ThemeContext', () => ({ useTheme: () => ({ theme: 'light', setTheme: vi.fn() }) }));

describe('SidebarUserMenu', () => {
  it('opens another organization when it is chosen', async () => {
    const switchOrganization = vi.fn().mockResolvedValue(undefined);
    vi.mocked(useAuth).mockReturnValue({
      user: { user_id: 'user-1', name: 'Ada Curator', email: 'ada@example.org' },
      memberships: [
        { organization_id: 'org-1', name: 'First Museum', slug: 'first', role: 'admin' },
        { organization_id: 'org-2', name: 'Second Museum', slug: 'second', role: 'admin' },
      ],
      activeOrganizationId: 'org-1',
      isLoading: false,
      switchOrganization,
      logout: vi.fn(),
    } as unknown as ReturnType<typeof useAuth>);

    render(<MemoryRouter><SidebarUserMenu /></MemoryRouter>);
    fireEvent.click(screen.getByRole('button', { name: /Ada Curator|user menu/i }));
    fireEvent.click(screen.getByText('Second Museum'));

    await waitFor(() => expect(switchOrganization).toHaveBeenCalledExactlyOnceWith('org-2'));
  });

  it.each([true, false])('leads to the installation only for whoever runs it (%s)', (isPlatformAdmin) => {
    vi.mocked(useAuth).mockReturnValue({
      user: { user_id: 'user-1', name: 'Ada Curator', email: 'ada@example.org' },
      memberships: [{ organization_id: 'org-1', name: 'First Museum', slug: 'first', role: 'admin' }],
      activeOrganizationId: 'org-1',
      isLoading: false,
      isPlatformAdmin,
    } as unknown as ReturnType<typeof useAuth>);
    render(<MemoryRouter><SidebarUserMenu /></MemoryRouter>);
    fireEvent.click(screen.getByRole('button', { name: /Ada Curator|user menu/i }));
    const link = screen.queryByRole('link', { name: 'Installation' });
    if (isPlatformAdmin) expect(link).toHaveAttribute('href', '/admin');
    else expect(link).not.toBeInTheDocument();
  });
});
