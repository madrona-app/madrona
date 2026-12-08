/** How a patron stands with the library, for the desk and their page. */
import { useQuery } from '@tanstack/react-query';
import { getLibraryDeskPatron, libraryDeskPatronKey } from '../../../lib/api/library';

export function useDeskPatron(orgId: string | undefined, patronId: string | null | undefined) {
  return useQuery({
    queryKey: libraryDeskPatronKey(orgId ?? '', patronId ?? ''),
    queryFn: () => getLibraryDeskPatron(orgId!, patronId!),
    enabled: !!orgId && !!patronId,
    // Just found by their card, they aren't asked for again.
    staleTime: 10_000,
    retry: false,
  });
}
