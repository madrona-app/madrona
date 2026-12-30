import { ScrollText } from 'lucide-react';
import { ActivityLog } from '../../components/activity/ActivityLog';
import { Page } from '../../components/installation/parts';
import { useOrganizations } from './api';
import { ACTIVITY_TABS } from './tabs';

export default function ActivityPage() {
  const organizations = useOrganizations();
  return (
    <Page icon={ScrollText} title="Activity" intro="Who signed in, and who was given or lost access, in every organization." tabs={ACTIVITY_TABS}>
      <ActivityLog path="/platform/audit-logs" organizations={organizations.data ?? []} />
    </Page>
  );
}
