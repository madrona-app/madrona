/**
 * NewIllSystemPage — connect another interlibrary loan system to Bridge.
 *
 * Route: /organizations/:orgId/bridge/setup/connectors/new/ill-system
 */
import { useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getConnectorDefinitions } from '../../lib/api';
import { illKeys } from '../../lib/api/ill';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import IllSystemForm from '../../components/bridge/IllSystemForm';
import { ILL_SYSTEM_KEY } from '../../components/bridge/illSystems';

export default function NewIllSystemPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const { data: definitions, isLoading } = useQuery({ queryKey: ['connector-definitions'], queryFn: getConnectorDefinitions });
  const definition = definitions?.find((d) => d.key === ILL_SYSTEM_KEY);
  const back = `/organizations/${orgId}/bridge/setup/connectors`;

  return (
    <div className="max-w-3xl mx-auto py-10 px-5">
      <h1 className="text-2xl font-semibold text-ink mb-2">Connect an interlibrary loan system</h1>
      <p className="text-archive mb-6">
        Loans are passed to it, and come from it, for libraries outside your group. Once it is connected, choose it for
        those libraries in the directory.
      </p>
      {isLoading && <MadronaLoader variant="inline" />}
      {!isLoading && !definition && (
        <p role="alert" className="text-sm text-semantic-error">The Interlibrary loan system connector isn’t installed here.</p>
      )}
      {definition && (
        <IllSystemForm
          orgId={orgId}
          definitionId={definition.connector_definition_id}
          canEdit={hasPermission('connectors.edit')}
          onCancel={() => navigate(back)}
          onSaved={(saved) => {
            void queryClient.invalidateQueries({ queryKey: ['connector-instances'] });
            void queryClient.invalidateQueries({ queryKey: illKeys.systems(orgId) });
            // Where the address to give the other system is.
            navigate(saved.config?.kind === 'iso18626' ? `${back}/${saved.connector_instance_id}` : back);
          }}
        />
      )}
    </div>
  );
}
