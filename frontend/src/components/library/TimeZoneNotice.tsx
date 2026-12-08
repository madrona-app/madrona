/**
 * TimeZoneNotice — the library's clock hasn't been set: its organization's
 * time zone is still UTC, as it is when an organization is made. In the
 * Americas that ends each day, and each loan, in the afternoon or evening.
 * Said to those who can see to it.
 */
import { useContext } from 'react';
import { Link } from 'react-router-dom';
import { Clock } from 'lucide-react';
import { OrgContext } from '../../contexts/orgContextTypes';
import { usePermissions } from '../../hooks/usePermissions';
import { linkClass } from './libraryStyles';

export default function TimeZoneNotice({ orgId }: { orgId: string }) {
  const org = useContext(OrgContext)?.organizations.find((o) => o.organization_id === orgId);
  const { hasPermission } = usePermissions();
  const canSet = hasPermission('org.manage_settings');
  if (org?.organization_timezone !== 'UTC' || !(canSet || hasPermission('library.manage'))) return null;
  return (
    <div className="flex gap-3 rounded-lg border border-copper/50 bg-copper/10 p-4 mb-4">
      <Clock size={20} className="mt-0.5 shrink-0 text-copper-dark" aria-hidden="true" />
      <div>
        <p className="font-medium text-ink">The library’s time zone isn’t set</p>
        <p className="text-sm text-ink">
          Its days, and the loans due on them, end at midnight UTC.{' '}
          {canSet ? <>Choose its time zone in the <Link to={`/organizations/${orgId}/settings`} className={linkClass}>organization’s settings</Link>.</>
            : 'An administrator of the organization can set it.'}
        </p>
      </div>
    </div>
  );
}
