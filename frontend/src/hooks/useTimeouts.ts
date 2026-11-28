import { useCallback, useEffect, useMemo, useRef } from 'react';

type TimeoutId = ReturnType<typeof setTimeout>;

export interface Timeouts {
  /**
   * Run `fn` after `ms`. A `key` makes the timer replaceable: scheduling
   * again with the same key cancels the one still pending, so a superseded
   * step (raising a section the user has already moved past) never runs.
   */
  schedule: (fn: () => void, ms: number, key?: string) => void;
  /** Cancel the pending timer with this key, if there is one. */
  cancel: (key: string) => void;
}

/**
 * Timers owned by a component, all cancelled when it unmounts.
 *
 * A bare setTimeout outlives the component that set it. When its callback
 * reads `document`, it can fire after a test has torn the DOM down, and
 * Vitest fails the whole run on the resulting "ReferenceError: document is
 * not defined", even with every test passing. In the app it does work
 * against a page that is gone.
 */
export function useTimeouts(): Timeouts {
  const pendingRef = useRef(new Set<TimeoutId>());
  const keyedRef = useRef(new Map<string, TimeoutId>());

  const cancel = useCallback((key: string) => {
    const id = keyedRef.current.get(key);
    if (id === undefined) return;
    clearTimeout(id);
    pendingRef.current.delete(id);
    keyedRef.current.delete(key);
  }, []);

  const schedule = useCallback(
    (fn: () => void, ms: number, key?: string) => {
      if (key !== undefined) cancel(key);
      const id = setTimeout(() => {
        pendingRef.current.delete(id);
        if (key !== undefined && keyedRef.current.get(key) === id) {
          keyedRef.current.delete(key);
        }
        fn();
      }, ms);
      pendingRef.current.add(id);
      if (key !== undefined) keyedRef.current.set(key, id);
    },
    [cancel]
  );

  useEffect(() => {
    const pending = pendingRef.current;
    const keyed = keyedRef.current;
    return () => {
      pending.forEach(clearTimeout);
      pending.clear();
      keyed.clear();
    };
  }, []);

  return useMemo(() => ({ schedule, cancel }), [schedule, cancel]);
}
