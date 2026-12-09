/**
 * Whether someone can look in other libraries for what theirs hasn't got: there
 * are libraries to borrow from, and their role lets them.
 */
import { useQuery } from '@tanstack/react-query';
import { getIllMe, illKeys } from '../lib/api/ill';
import { usePermissions } from './usePermissions';

export function useInterlibraryLoan(orgId: string) {
  const { hasPermission } = usePermissions();
  const mayView = hasPermission('ill.view');
  const { data } = useQuery({ queryKey: illKeys.me(orgId), queryFn: () => getIllMe(orgId), enabled: mayView && !!orgId });
  const maySearch = mayView && !!data?.in_use;
  return { maySearch, mayRequest: maySearch && hasPermission('ill.request') };
}
