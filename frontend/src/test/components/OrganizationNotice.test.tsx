import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { OrganizationNotice } from '../../components/OrganizationNotice';

const { useAuthMock } = vi.hoisted(() => ({ useAuthMock: vi.fn() }));
vi.mock('../../hooks/useAuth', () => ({ useAuth: useAuthMock }));

const notice = {
  text: 'Maintenance on Sunday.',
  links: [
    { label: 'Details', url: 'https://status.example.org/1' },
    { label: 'Get help', url: 'https://help.example.org' },
  ],
};

describe('OrganizationNotice', () => {
  beforeEach(() => {
    useAuthMock.mockReturnValue({
      activeOrganizationId: 'org-1',
      memberships: [
        { organization_id: 'org-1', notice },
        { organization_id: 'org-2', notice: { text: 'The other one.' } },
      ],
    });
  });

  it('shows the notice and its links for the organization in use', () => {
    render(<OrganizationNotice />);
    expect(screen.getByRole('complementary', { name: 'Notice' })).toHaveTextContent('Maintenance on Sunday.');
    const link = screen.getByRole('link', { name: /Details/ });
    expect(link).toHaveAttribute('href', 'https://status.example.org/1');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.queryByText('The other one.')).not.toBeInTheDocument();
  });

  it('shows one with no links', () => {
    useAuthMock.mockReturnValue({ activeOrganizationId: 'org-2', memberships: [{ organization_id: 'org-2', notice: { text: 'The other one.' } }] });
    render(<OrganizationNotice />);
    expect(screen.getByText('The other one.')).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });

  it('renders nothing without a notice, or before anyone is signed in', () => {
    useAuthMock.mockReturnValue({ activeOrganizationId: 'org-1', memberships: [{ organization_id: 'org-1', notice: null }] });
    const { container, rerender } = render(<OrganizationNotice />);
    expect(container).toBeEmptyDOMElement();
    useAuthMock.mockReturnValue({ activeOrganizationId: null, memberships: undefined });
    rerender(<OrganizationNotice />);
    expect(container).toBeEmptyDOMElement();
  });
});
