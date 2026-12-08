import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import TimeZoneNotice from '../../../components/library/TimeZoneNotice';
import { OrgContext, type OrgContextValue } from '../../../contexts/orgContextTypes';
import * as usePermissionsHook from '../../../hooks/usePermissions';

vi.mock('../../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
const perms = vi.mocked(usePermissionsHook.usePermissions);
const grant = (...keys: string[]) => perms.mockReturnValue({ hasPermission: (k: string) => keys.includes(k) } as never);

function renderIn(zone: string) {
  const org = { organization_id: 'org-1', organization_name: 'A library', organization_slug: 'a', organization_timezone: zone, role: 'admin' };
  const elsewhere = { ...org, organization_id: 'org-2', organization_timezone: 'UTC' };
  return render(
    <MemoryRouter>
      <OrgContext.Provider value={{ organizations: [elsewhere, org] } as unknown as OrgContextValue}>
        <TimeZoneNotice orgId="org-1" />
      </OrgContext.Provider>
    </MemoryRouter>,
  );
}

describe('TimeZoneNotice', () => {
  beforeEach(() => grant('org.manage_settings'));

  it('says the library’s clock isn’t set, and where to set it', () => {
    renderIn('UTC');
    expect(screen.getByText('The library’s time zone isn’t set')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'organization’s settings' })).toHaveAttribute('href', '/organizations/org-1/settings');
  });

  it('or who can', () => {
    grant('library.manage');
    renderIn('UTC');
    expect(screen.getByText(/An administrator of the organization can set it/)).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });

  it('says nothing once it is set, nor to staff who can’t see to it', () => {
    const { container, unmount } = renderIn('America/New_York');
    expect(container).toBeEmptyDOMElement();
    unmount();
    grant('library.circulation.edit');
    expect(renderIn('UTC').container).toBeEmptyDOMElement();
  });

  it('says nothing where the organization isn’t known', () => {
    const { container } = render(<MemoryRouter><TimeZoneNotice orgId="org-1" /></MemoryRouter>);
    expect(container).toBeEmptyDOMElement();
  });
});
