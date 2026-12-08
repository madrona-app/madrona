/**
 * IllNewRequestPage — ask for something no catalog searched has, choosing the
 * libraries to ask.
 *
 * Route: /organizations/:orgId/bridge/ill/requests/new     Takes ill.request.
 */
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { ArrowLeftRight } from 'lucide-react';
import { illRequestKeys } from '../../../lib/api/illRequests';
import { usePermissions } from '../../../hooks/usePermissions';
import IllRequestForm from '../../../components/bridge/IllRequestForm';
import { PageHeader } from '../../../components/bridge/illUi';
import { linkClass } from '../../../components/bridge/illStyles';

export default function IllNewRequestPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const list = `/organizations/${orgId}/bridge/ill/requests`;
  return (
    <div className="max-w-4xl mx-auto">
      <p className="mb-2 text-sm"><Link to={list} className={linkClass}>All requests</Link></p>
      <PageHeader icon={ArrowLeftRight} title="New request"
        intro={<>For what isn’t in a catalog you can search. <Link to={`/organizations/${orgId}/bridge/ill/search`} className={linkClass}>Search first</Link></>} />
      {hasPermission('ill.request')
        ? (
          <div className="bg-parchment border border-lichen rounded-lg px-6 py-4">
            <IllRequestForm orgId={orgId} onCancel={() => navigate(list)}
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
