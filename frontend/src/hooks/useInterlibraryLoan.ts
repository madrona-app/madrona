/**
 * Whether someone can use interlibrary loan, from another app: it is in
 * Bridge, so Bridge is on, and their role lets them.
 */
import { useContext } from 'react';
import { AuthContext } from '../contexts/AuthContext';
import { usePermissions } from './usePermissions';

export function useInterlibraryLoan() {
  // useContext, not useAuth, which throws where nobody can be signed in.
  const bridge = useContext(AuthContext)?.hasAppAccess('bridge') ?? false;
  const { hasPermission } = usePermissions();
  return { maySearch: bridge && hasPermission('ill.view'), mayRequest: bridge && hasPermission('ill.request') };
}
