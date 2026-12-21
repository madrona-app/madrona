import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { HOSTED_PASSWORD_RULES } from '../fixtures/passwordRules';

const { apiFetchMock } = vi.hoisted(() => ({ apiFetchMock: vi.fn() }));
vi.mock('../../lib/apiClient', () => ({ apiFetch: apiFetchMock }));

import { usePasswordRules, resetPasswordRulesCache } from '../../hooks/usePasswordRules';

describe('usePasswordRules', () => {
  beforeEach(() => {
    apiFetchMock.mockReset();
    resetPasswordRulesCache();
  });

  it("loads the server's rule once for every form on the page", async () => {
    apiFetchMock.mockResolvedValue(HOSTED_PASSWORD_RULES);
    const first = renderHook(() => usePasswordRules());
    expect(first.result.current).toBeNull();
    await waitFor(() => expect(first.result.current).toEqual(HOSTED_PASSWORD_RULES));

    const second = renderHook(() => usePasswordRules());
    await waitFor(() => expect(second.result.current).toEqual(HOSTED_PASSWORD_RULES));
    expect(apiFetchMock).toHaveBeenCalledTimes(1);
    expect(apiFetchMock).toHaveBeenCalledWith('/auth/password-rules');
  });

  it('stays null when the rule cannot be loaded, and asks again next time', async () => {
    apiFetchMock.mockRejectedValueOnce(new Error('offline'));
    const first = renderHook(() => usePasswordRules());
    await waitFor(() => expect(apiFetchMock).toHaveBeenCalledTimes(1));
    expect(first.result.current).toBeNull();

    apiFetchMock.mockResolvedValueOnce(HOSTED_PASSWORD_RULES);
    const second = renderHook(() => usePasswordRules());
    await waitFor(() => expect(second.result.current).toEqual(HOSTED_PASSWORD_RULES));
    expect(apiFetchMock).toHaveBeenCalledTimes(2);
  });

  it('ignores an answer that is not a password rule', async () => {
    apiFetchMock.mockResolvedValue({ install_required: true });
    const { result } = renderHook(() => usePasswordRules());
    await waitFor(() => expect(apiFetchMock).toHaveBeenCalledTimes(1));
    await Promise.resolve();
    expect(result.current).toBeNull();
  });
});
