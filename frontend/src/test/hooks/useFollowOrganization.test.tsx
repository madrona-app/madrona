import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useFollowOrganization } from '../../hooks/useFollowOrganization';
import { useAuth } from '../../hooks/useAuth';

vi.mock('../../hooks/useAuth', () => ({ useAuth: vi.fn() }));

const setActiveOrganization = vi.fn().mockResolvedValue(undefined);

/** A switch that finishes when the test says so. */
function pendingSwitch() {
  let finish!: () => void;
  let fail!: () => void;
  setActiveOrganization.mockReturnValueOnce(new Promise<void>((resolve, reject) => {
    finish = resolve;
    fail = () => reject(new Error('refused'));
  }));
  return { finish: () => act(async () => finish()), fail: () => act(async () => fail()) };
}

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

  describe('what it tells the page', () => {
    it('that nothing is on its way on a page of the current organization', () => {
      expect(renderHook(() => useFollowOrganization('org-1')).result.current).toBe(false);
      expect(renderHook(() => useFollowOrganization(undefined)).result.current).toBe(false);
    });

    it('that nothing is on its way for an organization the person is not a member of', () => {
      expect(renderHook(() => useFollowOrganization('org-9')).result.current).toBe(false);
    });

    it('to wait until the switch lands', async () => {
      const step = pendingSwitch();
      const page = renderHook(() => useFollowOrganization('org-2'));
      expect(page.result.current).toBe(true);
      current('org-2');
      await step.finish();
      expect(page.result.current).toBe(false);
    });

    it('to show itself when the switch fails, rather than wait for good', async () => {
      const step = pendingSwitch();
      const page = renderHook(() => useFollowOrganization('org-2'));
      expect(page.result.current).toBe(true);
      await step.fail();
      expect(page.result.current).toBe(false);
    });

    it('to show itself when the switch does not take', async () => {
      const step = pendingSwitch();
      const page = renderHook(() => useFollowOrganization('org-2'));
      await step.finish(); // still org-1
      expect(page.result.current).toBe(false);
    });

    it('the page put up again after the loading screen, when the switch finishes', async () => {
      const step = pendingSwitch();
      renderHook(() => useFollowOrganization('org-2')).unmount();
      const again = renderHook(() => useFollowOrganization('org-2'));
      expect(again.result.current).toBe(true);
      await step.finish(); // did not take
      expect(again.result.current).toBe(false);
      expect(setActiveOrganization).toHaveBeenCalledTimes(1);
    });

    it('to wait again for a second switch to the same organization', async () => {
      const first = pendingSwitch();
      const page = renderHook(({ org }) => useFollowOrganization(org), { initialProps: { org: 'org-2' } });
      await first.fail();
      page.rerender({ org: 'org-1' }); // back on the current organization
      const second = pendingSwitch();
      page.rerender({ org: 'org-2' });
      expect(page.result.current).toBe(true);
      await second.fail();
      expect(page.result.current).toBe(false);
    });
  });
});
