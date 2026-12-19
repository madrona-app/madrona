import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook } from '@testing-library/react';
import { useFollowOrganization } from '../../hooks/useFollowOrganization';
import { useAuth } from '../../hooks/useAuth';

vi.mock('../../hooks/useAuth', () => ({ useAuth: vi.fn() }));

const setActiveOrganization = vi.fn().mockResolvedValue(undefined);

function current(activeOrganizationId: string | null) {
  vi.mocked(useAuth).mockReturnValue({
    activeOrganizationId,
    // A new list each time, as every refresh of the account gives.
    memberships: [{ organization_id: 'org-1' }, { organization_id: 'org-2' }],
    setActiveOrganization,
  } as unknown as ReturnType<typeof useAuth>);
}

describe('useFollowOrganization', () => {
  beforeEach(() => {
    current('org-1');
    renderHook(() => useFollowOrganization('org-1')); // forgets the last one followed
    setActiveOrganization.mockClear();
  });

  it('leaves the current organization alone', () => {
    renderHook(() => useFollowOrganization('org-1'));
    renderHook(() => useFollowOrganization(undefined));
    expect(setActiveOrganization).not.toHaveBeenCalled();
  });

  it('makes the organization of the page the current one', () => {
    renderHook(() => useFollowOrganization('org-2'));
    expect(setActiveOrganization).toHaveBeenCalledExactlyOnceWith('org-2');
  });

  it('leaves an organization the person is not a member of alone', () => {
    renderHook(() => useFollowOrganization('org-9'));
    expect(setActiveOrganization).not.toHaveBeenCalled();
  });

  it('asks once where it does not take, though the page comes down and goes up again', () => {
    const page = renderHook(() => useFollowOrganization('org-2'));
    current('org-1');
    page.rerender();
    page.unmount();
    renderHook(() => useFollowOrganization('org-2'));
    expect(setActiveOrganization).toHaveBeenCalledTimes(1);
  });

  it('follows back and forth', () => {
    const page = renderHook(({ org }) => useFollowOrganization(org), { initialProps: { org: 'org-2' } });
    current('org-2');
    page.rerender({ org: 'org-2' });
    page.rerender({ org: 'org-1' });
    current('org-1');
    page.rerender({ org: 'org-1' });
    page.rerender({ org: 'org-2' });
    expect(setActiveOrganization.mock.calls).toEqual([['org-2'], ['org-1'], ['org-2']]);
  });
});
