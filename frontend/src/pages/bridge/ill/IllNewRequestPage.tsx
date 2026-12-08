/**
 * IllNewRequestPage — ask for something no catalog searched has, choosing the
 * libraries to ask.
 *
 * Route: /organizations/:orgId/bridge/ill/requests/new   (?patron)   Takes ill.request.
 */
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { ArrowLeftRight } from 'lucide-react';
import { illRequestKeys } from '../../../lib/api/illRequests';
import { useIllPatron } from '../../../hooks/useIllPatron';
import { usePermissions } from '../../../hooks/usePermissions';
import IllPatronNote from '../../../components/bridge/IllPatronNote';
import IllRequestForm from '../../../components/bridge/IllRequestForm';
import { PageHeader } from '../../../components/bridge/illUi';
import { linkClass } from '../../../components/bridge/illStyles';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { illSearchPath } from '../../../lib/otherLibraries';

export default function IllNewRequestPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const { patron, isLoading, failed } = useIllPatron(orgId);
  const list = `/organizations/${orgId}/bridge/ill/requests`;
  return (
    <div className="max-w-4xl mx-auto">
      <p className="mb-2 text-sm"><Link to={list} className={linkClass}>All requests</Link></p>
      <PageHeader icon={ArrowLeftRight} title="New request"
        intro={<>For what isn’t in a catalog you can search. <Link to={illSearchPath(orgId, {}, patron?.id)} className={linkClass}>Search first</Link></>} />
      <IllPatronNote orgId={orgId} patron={patron} failed={failed} without={`${list}/new`} />
      {isLoading ? <MadronaLoader /> : hasPermission('ill.request')
        ? (
          <div className="bg-parchment border border-lichen rounded-lg px-6 py-4">
            <IllRequestForm key={patron?.id} orgId={orgId} forWhom={patron?.forWhom} onCancel={() => navigate(list)}
              onPlaced={(made) => {
                queryClient.setQueryData(illRequestKeys.one(orgId, made.request_id), made);
                void queryClient.invalidateQueries({ queryKey: illRequestKeys.all(orgId) });
                navigate(`${list}/${made.request_id}`, { replace: true });
              }} />
          </div>
        )
        : <p className="text-sm text-ink">Your role lets you see requests, but not make them.</p>}
    </div>
  );
}
