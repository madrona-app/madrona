import { useEffect, useSyncExternalStore } from 'react';
import { useAuth } from './useAuth';

// Outside the component: switching shows the loading screen, which takes the
// page down and puts it up again. Once for each page's organization, so that a
// switch that does not take is not asked for again and again.
let followed: string | null = null;

// The organization whose switch has finished, taken or not. Until then the
// page waits; after it, the page shows whatever the switch left, so a switch
// that does not take never holds the page for good. A store rather than state:
// the page that asked may be taken down before the switch finishes, and the one
// put up in its place has to hear that it has.
let settled: string | null = null;
const listeners = new Set<() => void>();

function settle(orgId: string | null): void {
  if (settled === orgId) return;
  settled = orgId;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

const settledOrganization = () => settled;

/**
 * Make the organization a page belongs to the current one.
 *
 * A link in an email, a bookmark or the Back button can open a page of another
 * organization the person belongs to. Without this the menus would go on
 * naming the previous one, with the person's permissions there, beside the
 * records of this one.
 *
 * Returns true while that switch is on its way. The page should wait for it:
 * its requests made before the switch lands are answered as the previous
 * organization, which can say that an app of this one is switched off.
 */
export function useFollowOrganization(orgId: string | undefined): boolean {
  const { activeOrganizationId, memberships, setActiveOrganization } = useAuth();
  const finished = useSyncExternalStore(subscribe, settledOrganization);

  const member = !!orgId && !!memberships?.some((org) => org.organization_id === orgId);
  const switching = !!orgId && !!activeOrganizationId && orgId !== activeOrganizationId && member
    && finished !== orgId;

  useEffect(() => {
    if (!orgId || !activeOrganizationId) return;
    if (orgId === activeOrganizationId) {
      followed = null;
      settle(null);
      return;
    }
    if (followed === orgId || !member) return;
    followed = orgId;
    settle(null);
    const done = () => settle(orgId);
    // AuthContext logs a failure; the page then shows as it is, as before.
    setActiveOrganization(orgId).then(done, done);
  }, [orgId, activeOrganizationId, member, setActiveOrganization]);

  return switching;
}
