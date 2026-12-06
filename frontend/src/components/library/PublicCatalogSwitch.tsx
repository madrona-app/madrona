/**
 * PublicCatalogSwitch — in Library settings: whether the library's catalog
 * is published on the organization's public site (Discover), at
 * /c/{slug}/library. The same setting as in Discover's own settings, here
 * so an organization with the Library app but not Collections can reach it.
 * Changing it needs `discover.publish`; the site itself needs the Discover
 * app. Backend: routers/collections_discover.py (discover-config).
 */
import { useContext, useId, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { getDiscoverConfig, updateDiscoverConfig } from '../../lib/api/discover';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { AuthContext } from '../../contexts/AuthContext';
import { usePermissions } from '../../hooks/usePermissions';

export default function PublicCatalogSwitch({ orgId }: { orgId: string }) {
  const id = useId();
  const queryClient = useQueryClient();
  const user = useContext(AuthContext)?.user;
  const { hasPermission } = usePermissions();
  const canPublish = hasPermission('discover.publish');
  // Unknown (no session details) counts as on: the note is only a hint.
  const siteOn = !user || (user.applications ?? []).some((a) => a.key === 'discover' && a.enabled);
  const config = useQuery({ queryKey: ['discover-config', orgId], queryFn: () => getDiscoverConfig(orgId), enabled: !!orgId });
  const [problem, setProblem] = useState('');
  const [status, setStatus] = useState('');
  const save = useMutation({
    mutationFn: (on: boolean) => updateDiscoverConfig(orgId, { library_catalog_enabled: on }),
    onSuccess: (_r, on) => {
      setProblem('');
      setStatus(on ? 'The catalog is published.' : 'The catalog isn’t published.');
      void queryClient.invalidateQueries({ queryKey: ['discover-config', orgId] });
    },
    onError: (err) => { setStatus(''); setProblem(getFriendlyErrorMessage(err)); },
  });
  const on = !!config.data?.library_catalog_enabled;

  return (
    <div className="space-y-3">
      <p className="text-sm text-archive">
        Publishes every record and holding not hidden from the public catalog at /c/your-site/library, without
        barcodes or staff notes.
        {!siteOn && (
          <>
            {' '}The organization&rsquo;s public site is off: turn on the Discover app in{' '}
            <Link to={`/organizations/${orgId}/admin/applications`}>Applications</Link> for anyone to see it.
          </>
        )}
      </p>
      {config.isError ? (
        <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(config.error)}</p>
      ) : (
        <div className="flex items-center gap-2">
          <input type="checkbox" id={`${id}-on`} className="h-4 w-4" checked={on}
            disabled={!canPublish || config.isLoading || save.isPending}
            onChange={(e) => save.mutate(e.target.checked)} />
          <label htmlFor={`${id}-on`} className="text-sm text-ink">Show the library catalog on the public site</label>
        </div>
      )}
      {!canPublish && (
        <p className="text-sm text-accessible-gray">Changing this requires permission to publish to the public site.</p>
      )}
      {problem && <p role="alert" className="text-sm text-semantic-error">{problem}</p>}
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">{status}</div>
    </div>
  );
}
