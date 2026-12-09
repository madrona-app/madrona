/**
 * useIllSearch — search every library for interlibrary loan, and hear what
 * has been found as they answer. A new search stops the one before it.
 * ``at`` is where: illSearchAt(orgId), or readerSearchAt(orgSlug).
 */
import { useCallback, useEffect, useState } from 'react';
import { illQueryIsEmpty, searchIll, type IllQuery, type IllResults } from '../lib/api/ill';
import { getFriendlyErrorMessage } from '../lib/apiClient';

export interface IllSearch {
  results: IllResults | null;
  error: string;
  searching: boolean;
  /** Ask again, for those that didn't answer. */
  again: () => void;
}

interface Heard { of: string; results: IllResults | null; error: string; done: boolean }

export function useIllSearch(at: string, query: IllQuery): IllSearch {
  const [round, setRound] = useState(0);
  const [heard, setHeard] = useState<Heard | null>(null);
  const asked = JSON.stringify(query);
  // What was heard of another search isn't this one's.
  const of = `${at} ${round} ${asked}`;
  const now = heard?.of === of ? heard : null;
  const empty = illQueryIsEmpty(query);

  useEffect(() => {
    if (empty) return;
    const stop = new AbortController();
    const hear = (change: Partial<Heard>) => {
      if (stop.signal.aborted) return;
      setHeard((h) => ({ ...(h?.of === of ? h : { of, results: null, error: '', done: false }), ...change }));
    };
    searchIll(at, JSON.parse(asked) as IllQuery, (results) => hear({ results }), stop.signal).then(
      () => hear({ done: true }),
      (err: unknown) => hear({ error: getFriendlyErrorMessage(err), done: true }),
    );
    return () => stop.abort();
  }, [at, asked, of, empty]);

  return {
    results: now?.results ?? null,
    error: now?.error ?? '',
    searching: !empty && !now?.done,
    again: useCallback(() => setRound((n) => n + 1), []),
  };
}
