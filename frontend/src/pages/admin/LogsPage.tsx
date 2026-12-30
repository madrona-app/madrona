import { ScrollText } from 'lucide-react';
import { Navigate, useParams } from 'react-router-dom';
import { ActivityLog } from '../../components/activity/ActivityLog';
import { PageHeader } from '../../components/ui/PageHeader';
import { getDefaultLandingPath } from '../../hooks/useActiveProduct';
import { useAuth } from '../../hooks/useAuth';

/** Who signed in to this organization, and who was given or lost access to it. */
export default function LogsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { user, isPlatformAdmin, applications } = useAuth();
  if (!orgId || !(isPlatformAdmin || user?.permissions?.includes('org.view_audit_logs'))) {
    return <Navigate to={orgId ? getDefaultLandingPath(orgId, applications) : '/'} replace />;
  }
  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
      <PageHeader icon={ScrollText} title="Access Log" intro="Who signed in, and who was given or lost access." />
      <ActivityLog path={`/organizations/${orgId}/audit-logs`} />
    </div>
  );
}
