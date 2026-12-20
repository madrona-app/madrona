/**
 * OrganizationNotice - A line across the top of the app for everyone in an
 * organization, set by a platform administrator: planned maintenance, where
 * to get help, what this organization is for.
 */

import { useAuth } from '../hooks/useAuth';

export function OrganizationNotice() {
  const { memberships, activeOrganizationId } = useAuth();
  const notice = memberships?.find((o) => o.organization_id === activeOrganizationId)?.notice;
  if (!notice?.text) return null;

  return (
    <aside aria-label="Notice" className="bg-stone/50 border-b border-lichen px-4 py-2 text-sm text-ink">
      <div className="max-w-7xl mx-auto flex flex-wrap items-center gap-x-4 gap-y-1">
        <span>{notice.text}</span>
        {notice.links?.map((link) => (
          <a
            key={link.url + link.label}
            href={link.url}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-bark underline underline-offset-2 rounded hover:text-copper-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30"
          >
            {link.label}
            <span className="sr-only"> (opens in a new tab)</span>
          </a>
        ))}
      </div>
    </aside>
  );
}
