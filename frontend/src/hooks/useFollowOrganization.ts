import { useEffect } from 'react';
import { useAuth } from './useAuth';

// Outside the component: switching shows the loading screen, which takes the
// page down and puts it up again. Once for each page's organization, so that a
// switch that does not take is not asked for again and again.
let followed: string | null = null;

/**
 * Make the organization a page belongs to the current one.
 *
 * A link in an email, a bookmark or the Back button can open a page of another
 * organization the person belongs to. Without this the menus would go on
 * naming the previous one, with the person's permissions there, beside the
 * records of this one.
 */
export function useFollowOrganization(orgId: string | undefined): void {
  const { activeOrganizationId, memberships, setActiveOrganization } = useAuth();

  useEffect(() => {
    if (!orgId || !activeOrganizationId) return;
    if (orgId === activeOrganizationId) {
      followed = null;
      return;
    }
    if (followed === orgId || !memberships?.some((org) => org.organization_id === orgId)) return;
    followed = orgId;
    // AuthContext logs a failure; the page still works, as before.
    setActiveOrganization(orgId).catch(() => undefined);
  }, [orgId, activeOrganizationId, memberships, setActiveOrganization]);
}
