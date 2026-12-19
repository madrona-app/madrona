import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../hooks/useAuth';
import { logger } from '../lib/logger';
import type { Organization } from '../contexts/AuthContext';
import AuthLayout, { AuthError } from './AuthLayout';

/**
 * What the members of an organization that is out of service see instead of
 * the app, where every page would only be refused: its notice, with the links
 * that say how to bring it back, their other organizations, and the way out.
 */
export default function OrganizationOffline({ organization }: { organization: Organization }) {
  const { memberships, switchOrganization, logout } = useAuth();
  const navigate = useNavigate();
  const [switching, setSwitching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { notice } = organization;
  const others = memberships.filter(
    (org) => org.organization_id !== organization.organization_id && org.in_service !== false
  );

  const open = async (orgId: string) => {
    setSwitching(true);
    setError(null);
    try {
      await switchOrganization(orgId);
    } catch (err) {
      logger.error('Failed to switch organization:', err);
      setError('That did not work. Please try again.');
      setSwitching(false);
    }
  };

  const signOut = async () => {
    await logout();
    navigate('/sign-in');
  };

  return (
    <AuthLayout title={`${organization.name} is offline`}>
      <div className="space-y-6 text-center">
        <p className="text-ink">
          {notice?.text || 'Your administrator can tell you why, and bring it back.'}
        </p>

        {!!notice?.links?.length && (
          <div className="space-y-3">
            {notice.links.map((link) => (
              <a
                key={link.url + link.label}
                href={link.url}
                target="_blank"
                rel="noopener noreferrer"
                className="btn-primary block w-full font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2"
              >
                {link.label}
                <span className="sr-only"> (opens in a new tab)</span>
              </a>
            ))}
          </div>
        )}

        {error && <AuthError message={error} />}

        {others.length > 0 && (
          <div>
            <h3 className="text-sm text-archive mb-2">Your other organizations</h3>
            <ul className="space-y-1">
              {others.map((org) => (
                <li key={org.organization_id}>
                  <button type="button" disabled={switching} onClick={() => open(org.organization_id)} className={LINK}>
                    {org.name}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        <button type="button" onClick={signOut} className={LINK}>
          Sign out
        </button>
      </div>
    </AuthLayout>
  );
}

const LINK =
  'font-medium text-bark underline underline-offset-2 rounded hover:text-copper-dark disabled:opacity-50 ' +
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30';
