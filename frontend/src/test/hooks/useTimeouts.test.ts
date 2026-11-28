import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook } from '@testing-library/react';
import { useTimeouts } from '../../hooks/useTimeouts';

describe('useTimeouts', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('runs a scheduled callback after its delay', () => {
    const { result } = renderHook(() => useTimeouts());
    const fn = vi.fn();

    result.current.schedule(fn, 100);
    vi.advanceTimersByTime(99);
    expect(fn).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it('cancels every pending timer on unmount', () => {
    const { result, unmount } = renderHook(() => useTimeouts());
    const keyed = vi.fn();
    const unkeyed = vi.fn();

    result.current.schedule(keyed, 50, 'raise');
    result.current.schedule(unkeyed, 200);
    unmount();

    expect(vi.getTimerCount()).toBe(0);
    vi.runAllTimers();
    expect(keyed).not.toHaveBeenCalled();
    expect(unkeyed).not.toHaveBeenCalled();
  });

  it('replaces a pending timer scheduled with the same key', () => {
    const { result } = renderHook(() => useTimeouts());
    const first = vi.fn();
    const second = vi.fn();

    result.current.schedule(first, 50, 'raise');
    result.current.schedule(second, 50, 'raise');
    vi.runAllTimers();

    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });

  it('leaves timers with other keys, or none, alone', () => {
    const { result } = renderHook(() => useTimeouts());
    const a = vi.fn();
    const b = vi.fn();
    const c = vi.fn();

    result.current.schedule(a, 50, 'a');
    result.current.schedule(b, 50, 'b');
    result.current.schedule(c, 50);
    result.current.cancel('a');
    vi.runAllTimers();

    expect(a).not.toHaveBeenCalled();
    expect(b).toHaveBeenCalledTimes(1);
    expect(c).toHaveBeenCalledTimes(1);
  });

  it('cancel of a key that already ran, or never existed, is harmless', () => {
    const { result } = renderHook(() => useTimeouts());
    const fn = vi.fn();

    result.current.schedule(fn, 10, 'k');
    vi.runAllTimers();
    expect(() => result.current.cancel('k')).not.toThrow();
    expect(() => result.current.cancel('missing')).not.toThrow();
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it('keeps the same functions across renders', () => {
    const { result, rerender } = renderHook(() => useTimeouts());
    const first = result.current;
    rerender();
    expect(result.current).toBe(first);
  });
});
