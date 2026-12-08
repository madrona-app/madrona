/**
 * What was scanned at the desk, and what came of it, newest first. Scans are
 * seen to one after another, in order, so the next can be scanned while the
 * last is being seen to.
 */
import { useCallback, useRef, useState } from 'react';
import type { DeskOutcome } from './deskText';

const SHOWN = 8;

export interface DeskEntry extends Partial<DeskOutcome> {
  id: number;
  /** What was scanned. */
  code: string;
  state: 'working' | 'done' | 'refused';
  /** Whose it was, once it was seen to: the patron lent to. */
  whose?: string | null;
  /** Refused because no copy has this barcode. */
  unknown?: boolean;
}

/** A scan that came to nothing because no copy has that barcode. */
export class NoSuchCopy extends Error {}

export function useDeskLog() {
  const [entries, setEntries] = useState<DeskEntry[]>([]);
  const next = useRef(1);
  const line = useRef<Promise<void>>(Promise.resolve());

  /** See to ``code`` once what was scanned before it is done. ``work`` says
   * what came of it (nothing, and it isn't shown), or throws why not;
   * ``whose`` it is by then. */
  const scan = useCallback((code: string, work: () => Promise<DeskOutcome | null>, whose?: () => string | null) => {
    const id = next.current;
    next.current += 1;
    const change = (fields: Partial<DeskEntry>) =>
      setEntries((all) => all.map((e) => (e.id === id ? { ...e, ...fields } : e)));
    setEntries((all) => [{ id, code, state: 'working' as const }, ...all].slice(0, SHOWN));
    line.current = line.current.then(async () => {
      const of = whose?.();
      try {
        const outcome = await work();
        if (outcome) change({ state: 'done', whose: of, ...outcome });
        else setEntries((all) => all.filter((e) => e.id !== id));
      } catch (err) {
        change({ state: 'refused', whose: of, said: (err as Error).message, unknown: err instanceof NoSuchCopy });
      }
    });
  }, []);

  /** It has been dealt with another way. */
  const remove = useCallback((id: number) => setEntries((all) => all.filter((e) => e.id !== id)), []);

  /** Show no more of what has been seen to, but what is ``whose``. */
  const forget = useCallback((whose: string | null) => setEntries((all) => all.filter((e) => (
    e.state === 'working' || e.whose === whose
  ))), []);

  return { entries, scan, remove, forget, working: entries.some((e) => e.state === 'working') };
}
