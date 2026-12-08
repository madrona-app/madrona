/**
 * NewLibrarySystemPage — connect a library's catalog to Bridge.
 *
 * Route: /organizations/:orgId/bridge/setup/connectors/new/library-system
 */
import { useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getConnectorDefinitions } from '../../lib/api';
import { illKeys } from '../../lib/api/ill';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import LibrarySystemForm from '../../components/bridge/LibrarySystemForm';
import { LIBRARY_SYSTEM_KEY } from '../../components/bridge/librarySystems';

export default function NewLibrarySystemPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const { data: definitions, isLoading } = useQuery({ queryKey: ['connector-definitions'], queryFn: getConnectorDefinitions });
  const definition = definitions?.find((d) => d.key === LIBRARY_SYSTEM_KEY);
  const back = `/organizations/${orgId}/bridge/setup/connectors`;

  return (
    <div className="max-w-3xl mx-auto py-10 px-5">
      <h1 className="text-2xl font-semibold text-ink mb-2">Connect a library system</h1>
      <p className="text-archive mb-6">
        Interlibrary loan searches its catalog where it is, over Z39.50. Once it is connected, choose it for its
        libraries in the directory.
      </p>
      {isLoading && <MadronaLoader variant="inline" />}
      {!isLoading && !definition && (
        <p role="alert" className="text-sm text-semantic-error">The Library system connector isn’t installed here.</p>
      )}
      {definition && (
        <LibrarySystemForm
          orgId={orgId}
          definitionId={definition.connector_definition_id}
          canEdit={hasPermission('connectors.edit')}
          onCancel={() => navigate(back)}
          onSaved={() => {
            void queryClient.invalidateQueries({ queryKey: ['connector-instances'] });
            void queryClient.invalidateQueries({ queryKey: illKeys.connections(orgId) });
            navigate(back);
          }}
        />
      )}
    </div>
  );
}
