import { useCallback } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getLibraryPatronSession, OFF_SESSION } from '../../../lib/api/discoverLibraryPatron';

export const patronSessionKey = (orgSlug: string) => ['library-patron-session', orgSlug] as const;
export const myRequestsKey = (orgSlug: string) => ['library-patron-requests', orgSlug] as const;

/**
 * Whether this library takes requests from its public catalog, what it tells
 * patrons, when it is closed, and who is signed in. Any failure reads as "off", so no control
 * is shown that cannot work.
 */
export function useLibraryPatronSession(orgSlug: string | undefined) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: patronSessionKey(orgSlug ?? ''),
    queryFn: async () => {
      try {
        return await getLibraryPatronSession(orgSlug!);
      } catch {
        return OFF_SESSION;
      }
    },
    enabled: !!orgSlug,
    staleTime: 60_000,
    retry: false,
  });
  const refresh = useCallback(() => {
    if (!orgSlug) return Promise.resolve();
    return queryClient.invalidateQueries({ queryKey: patronSessionKey(orgSlug) });
  }, [orgSlug, queryClient]);
  const state = query.data ?? OFF_SESSION;
  return {
    isLoading: query.isLoading, enabled: state.enabled, note: state.note, closed: state.closed, patron: state.patron, refresh,
  };
}
