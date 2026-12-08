/**
 * BridgeHomePage — where Bridge opens: interlibrary loan's requests, for those
 * whose libraries lend to one another through it; else its pipeline.
 *
 * Route: /organizations/:orgId/bridge
 */
import { Navigate, useParams } from 'react-router-dom';
import { useMyIllLibraries } from '../../hooks/useMyIllLibraries';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';

export default function BridgeHomePage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const loans = hasPermission('ill.view');
  const pipeline = hasPermission('pipelines.view');
  // Whoever may do both is here for loans if the organization makes any.
  const { mayActFor, isLoading } = useMyIllLibraries(orgId, loans && pipeline);
  if (loans && pipeline && isLoading) return <div className="flex justify-center py-20"><MadronaLoader /></div>;
  const page = loans && (!pipeline || mayActFor.length > 0) ? 'ill/requests' : pipeline ? 'pipeline' : 'runs';
  return <Navigate to={`/organizations/${orgId}/bridge/${page}`} replace />;
}
