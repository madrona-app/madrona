/**
 * LibraryHomePage — where the Library opens: its catalog; or interlibrary loan's
 * requests, for those who only do that.
 *
 * Route: /organizations/:orgId/library
 */
import { Navigate, useParams } from 'react-router-dom';
import { usePermissions } from '../../hooks/usePermissions';
import LibraryRecordsPage from './LibraryRecordsPage';

export default function LibraryHomePage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  if (!hasPermission('library.view') && hasPermission('ill.view')) {
    return <Navigate to={`/organizations/${orgId}/library/ill/requests`} replace />;
  }
  return <LibraryRecordsPage />;
}
