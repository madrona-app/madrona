import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import OrganizationOffline from '../../components/OrganizationOffline';
import { useAuth } from '../../hooks/useAuth';
import type { Organization } from '../../contexts/AuthContext';
import { checkA11y, formatViolations } from '../a11y';

vi.mock('../../hooks/useAuth', () => ({ useAuth: vi.fn() }));
vi.mock('../../lib/logger', () => ({ logger: { error: vi.fn() } }));
const navigate = vi.fn();
vi.mock('react-router-dom', async (original) => ({ ...(await original<object>()), useNavigate: () => navigate }));

const offline = {
  organization_id: 'org-1',
  name: 'First Museum',
  in_service: false,
  notice: { text: 'Closed for the move.', links: [{ label: 'Get help', url: 'https://help.example.org' }] },
} as unknown as Organization;
const switchOrganization = vi.fn();
const logout = vi.fn().mockResolvedValue(undefined);

function show(organization: Organization = offline) {
  return render(<MemoryRouter><OrganizationOffline organization={organization} /></MemoryRouter>);
}

describe('OrganizationOffline', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue({
      memberships: [
        offline,
        { organization_id: 'org-2', name: 'Second Museum', in_service: true },
        { organization_id: 'org-3', name: 'Third Museum', in_service: false },
      ],
      switchOrganization,
      logout,
    } as unknown as ReturnType<typeof useAuth>);
  });

  it('says so, with the notice and its links', async () => {
    const { container } = show();
    expect(screen.getByRole('heading', { name: 'First Museum is offline' })).toBeInTheDocument();
    expect(screen.getByText('Closed for the move.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Get help/ })).toHaveAttribute('href', 'https://help.example.org');
    const results = await checkA11y(container);
    expect(results.violations, formatViolations(results)).toEqual([]);
  });

  it('says who to ask where there is no notice', () => {
    show({ ...offline, notice: null });
    expect(screen.getByText(/Your administrator can tell you why/)).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });

  it('offers the other organizations that are in service', async () => {
    switchOrganization.mockRejectedValueOnce(new Error('no'));
    show();
    expect(screen.queryByText('Third Museum')).not.toBeInTheDocument();
    const other = screen.getByRole('button', { name: 'Second Museum' });
    fireEvent.click(other);
    expect(await screen.findByRole('alert')).toHaveTextContent('Please try again');
    fireEvent.click(other);
    await waitFor(() => expect(switchOrganization).toHaveBeenLastCalledWith('org-2'));
  });

  it('offers the way out', async () => {
    show();
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/sign-in'));
    expect(logout).toHaveBeenCalled();
  });
});
