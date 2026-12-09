/**
 * IllConnectionPage — connect a library's system, or another interlibrary loan
 * system; or change a connection, or remove it.
 *
 * Routes: /organizations/:orgId/library/ill/connections/new/library
 *         /organizations/:orgId/library/ill/connections/new/system
 *         /organizations/:orgId/library/ill/connections/:connectionId
 * It takes ill.manage. Backend: routers/ill_connections.py.
 */
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Plug } from 'lucide-react';
import { getIllConnection, illKeys, removeIllConnection, type IllConnectionType, type IllSavedConnection } from '../../../lib/api/ill';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { usePermissions } from '../../../hooks/usePermissions';
import ConfirmDialog from '../../../components/ConfirmDialog';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import IllSystemForm from '../../../components/ill/IllSystemForm';
import LibrarySystemForm from '../../../components/ill/LibrarySystemForm';
import { PageHeader } from '../../../components/ill/illUi';
import { button } from '../../../components/ill/illStyles';

const NEW: Record<IllConnectionType, string> = {
  'library-system': 'Connect a library',
  'ill-system': 'Connect a loan system',
};
const INTRO: Record<IllConnectionType, string> = {
  'library-system': 'Its catalog is searched along with the others. Once it’s connected, choose it for its libraries in the directory.',
  'ill-system': 'Loans are passed to it, and come from it, for libraries outside your group. Once it’s connected, choose it for those libraries in the directory.',
};
const REMOVED: Record<IllConnectionType, string> = {
  'library-system': 'Its libraries stay in the directory, but won’t be searched until you choose another connection for them.',
  'ill-system': 'Its libraries stay in the directory, but will be asked by hand until you choose another connection for them.',
};

/** ``type`` is what to connect; without it, the connection in the address is shown. */
export default function IllConnectionPage({ type }: { type?: IllConnectionType }) {
  const { orgId = '', connectionId = '' } = useParams<{ orgId: string; connectionId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const manages = hasPermission('ill.manage');
  const [status, setStatus] = useState('');
  const [problem, setProblem] = useState('');
  const [removing, setRemoving] = useState(false);
  const list = `/organizations/${orgId}/library/ill/connections`;
  const { data: saved, error } = useQuery({
    queryKey: illKeys.connection(orgId, connectionId),
    queryFn: () => getIllConnection(orgId, connectionId),
    enabled: manages && !type,
  });
  const back = { to: list, label: 'All connections' };

  if (!manages) return <p className="max-w-6xl mx-auto text-sm text-ink">Seeing this takes the permission to run interlibrary loan.</p>;
  const kind = type ?? saved?.type;
  if (!kind) {
    return (
      <div className="max-w-6xl mx-auto">
        <PageHeader icon={Plug} title="Connection" back={back} />
        {error ? <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(error)}</p> : <MadronaLoader />}
      </div>
    );
  }
  // What else says something of it: the lists, and the libraries that use it.
  const changed = () => Promise.all([illKeys.connections, illKeys.systems, illKeys.catalogs, illKeys.libraries].map(
    (key) => queryClient.invalidateQueries({ queryKey: key(orgId), exact: key !== illKeys.libraries }),
  ));
  const keep = (done: IllSavedConnection) => {
    queryClient.setQueryData(illKeys.connection(orgId, done.connector_instance_id), done);
    void changed();
    if (!type) return setStatus('Saved');
    // An ISO 18626 system is to be told an address, which is on its page.
    navigate(done.config.kind === 'iso18626' ? `${list}/${done.connector_instance_id}` : list, { replace: true });
  };
  const remove = async () => {
    setStatus('');
    setProblem('');
    try {
      await removeIllConnection(orgId, connectionId);
      void changed();
      navigate(list, { replace: true });
    } catch (err) {
      setProblem(getFriendlyErrorMessage(err));
    }
  };
  const Form = kind === 'library-system' ? LibrarySystemForm : IllSystemForm;
  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader icon={Plug} title={saved && !type ? saved.name : NEW[kind]} intro={INTRO[kind]} back={back}
        action={saved && !type && (
          <button type="button" className={button.tertiary} onClick={() => setRemoving(true)}>Remove</button>
        )} />
      {problem && <p role="alert" className="text-sm text-semantic-error mb-3">{problem}</p>}
      <Form key={type ?? connectionId} orgId={orgId} instance={type ? undefined : saved} onSaved={keep} onCancel={() => navigate(list)} />
      <p role="status" className="mt-3 text-sm text-ink">{status}</p>
      <ConfirmDialog isOpen={removing} onClose={() => setRemoving(false)} onConfirm={() => void remove()}
        title={`Remove ${saved?.name ?? 'this connection'}?`} message={REMOVED[kind]} confirmText="Remove" confirmStyle="danger" />
    </div>
  );
}
