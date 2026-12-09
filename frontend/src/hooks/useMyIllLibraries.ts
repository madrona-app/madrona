/**
 * The libraries someone acts for in interlibrary loan: those they work for;
 * or every one, if they run it.
 */
import { useQuery } from '@tanstack/react-query';
import { getIllLibraries, getIllMe, illKeys } from '../lib/api/ill';

export interface MyIllLibrary { library_id: string; name: string; code: string; borrows: boolean; lends: boolean; outside: boolean }

export function useMyIllLibraries(orgId: string, enabled = true) {
  const me = useQuery({ queryKey: illKeys.me(orgId), queryFn: () => getIllMe(orgId), enabled });
  const all = useQuery({
    queryKey: illKeys.libraries(orgId),
    queryFn: () => getIllLibraries(orgId),
    enabled: enabled && !!me.data,
  });
  const everything = me.data?.everything ?? false;
  const works = new Set(me.data?.libraries.map((l) => l.library_id));
  const inUse = (all.data?.items ?? []).filter((l) => l.is_active);
  // Those outside the group come last.
  const active: MyIllLibrary[] = [...inUse.filter((l) => !l.outside), ...inUse.filter((l) => l.outside)];
  const libraries = active.filter((l) => works.has(l.library_id) || (everything && !works.size && !l.outside));
  return {
    everything,
    /** Those to choose from: whoever runs it all and works for one starts with theirs. */
    libraries,
    /** Every one they may act for. */
    mayActFor: everything ? active : libraries,
    /** The whole directory's, in use now. */
    directory: active,
    isLoading: me.isLoading || all.isLoading,
    error: me.error ?? all.error,
  };
}
