import { useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Mail, ScrollText } from 'lucide-react';
import { bulkDeleteEmailEvents, getEmailEvents, getUsersByEmailStatus, updateUserEmailStatus } from '../../lib/api';
import { formatDateTime } from '@/lib/formatters';
import ConfirmDialog from '../../components/ConfirmDialog';
import { EmptyState } from '../../components/ui/EmptyState';
import { spaced } from '../../components/activity/actions';
import { Badge, Loaded, Page, Pager, Panel, Pills, Table } from '../../components/installation/parts';
import { message } from '../../components/installation/text';
import { ACTIVITY_TABS } from './tabs';

const LIMIT = 50;
const KEEP_DAYS = 90;
const KEY = ['installation', 'email'];

const WHY = { bounced: 'Address refused it', complaint: 'Marked it as spam' } as const;
type Stopped = keyof typeof WHY;

const TYPES = [
  { value: '', label: 'All' },
  { value: 'bounce', label: 'Refused' },
  { value: 'complaint', label: 'Marked as spam' },
];

/** People Madrona has stopped writing to, and the way to start again. */
function Unreachable() {
  const queryClient = useQueryClient();
  const people = useQuery({
    queryKey: [...KEY, 'unreachable'],
    queryFn: async () => {
      const found = await Promise.all(
        (Object.keys(WHY) as Stopped[]).map((status) => getUsersByEmailStatus({ status, limit: 100 })),
      );
      return found.flatMap((f) => f.items);
    },
  });
  const restore = useMutation({
    mutationFn: (userId: string) => updateUserEmailStatus(userId, 'active'),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['installation'] }),
  });

  return (
    <Panel title="People email no longer reaches" intro="Madrona stops writing to an address that refuses its email or marks it as spam.">
      {restore.isError && <p role="alert" className="mb-3 text-sm text-semantic-error">{message(restore.error, 'That did not work.')}</p>}
      <Loaded query={people} failed="They could not be loaded.">
        {(found) =>
          found.length === 0 ? (
            <p className="text-sm text-ink">None.</p>
          ) : (
            <ul className="divide-y divide-lichen">
              {found.map((p) => (
                <li key={p.user_id} className="flex flex-wrap items-center justify-between gap-3 py-2 text-sm">
                  <span className="min-w-0 break-all">
                    {p.email} <span className="text-archive">{WHY[p.email_status as Stopped] ?? spaced(p.email_status)}</span>
                  </span>
                  <button type="button" className="btn-tertiary" disabled={restore.isPending} onClick={() => restore.mutate(p.user_id)} aria-label={`Write to ${p.email} again`}>
                    Write to them again
                  </button>
                </li>
              ))}
            </ul>
          )
        }
      </Loaded>
    </Panel>
  );
}

export default function EmailActivityPage() {
  const queryClient = useQueryClient();
  const [type, setType] = useState('');
  const [offset, setOffset] = useState(0);
  const [asking, setAsking] = useState(false);
  const events = useQuery({
    queryKey: [...KEY, 'events', type, offset],
    queryFn: () => getEmailEvents({ event_type: (type || undefined) as 'bounce' | 'complaint' | undefined, limit: LIMIT, offset }),
    placeholderData: keepPreviousData,
  });
  const tidy = useMutation({
    mutationFn: () => {
      const before = new Date();
      before.setDate(before.getDate() - KEEP_DAYS);
      return bulkDeleteEmailEvents({ before_date: before.toISOString() });
    },
    onSuccess: () => setOffset(0),
    onSettled: () => queryClient.invalidateQueries({ queryKey: KEY }),
  });

  return (
    <Page icon={ScrollText} title="Activity" intro="Email that did not arrive, as the email service reports it." tabs={ACTIVITY_TABS}>
      <div className="space-y-6">
        <Unreachable />
        <section>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-4">
              <h2 className="text-base font-semibold text-ink">Reports</h2>
              <Pills label="Which" options={TYPES} value={type} onChange={(value) => { setType(value); setOffset(0); }} />
            </div>
            <button type="button" className="btn-tertiary" disabled={tidy.isPending} onClick={() => setAsking(true)}>
              Delete old reports
            </button>
          </div>
          <div role="status" className="mb-3 text-sm text-archive empty:hidden">
            {tidy.isError ? message(tidy.error, 'They could not be deleted.') : tidy.data?.message}
          </div>
          <Loaded query={events} failed="The reports could not be loaded.">
            {({ items, total }) =>
              items.length === 0 ? (
                <EmptyState icon={Mail} title="No reports" description="Every email arrived, as far as the email service has said." />
              ) : (
                <>
                  <Table caption="Reports of email that did not arrive" columns={[{ label: 'When' }, { label: 'Address' }, { label: 'What happened' }]}>
                    {items.map((e) => (
                      <tr key={e.event_id}>
                        <td className="whitespace-nowrap text-archive">{formatDateTime(e.created_at)}</td>
                        <td className="break-all">{e.email}</td>
                        <td>
                          <Badge tone={e.event_type === 'complaint' ? 'bad' : 'warning'}>{e.event_type === 'complaint' ? 'Marked as spam' : 'Refused'}</Badge>
                          {e.bounce_type && <span className="mt-1 block text-xs text-archive">{[e.bounce_type, e.bounce_subtype].filter(Boolean).join(', ')}</span>}
                        </td>
                      </tr>
                    ))}
                  </Table>
                  <Pager offset={offset} limit={LIMIT} total={total} onChange={setOffset} />
                </>
              )
            }
          </Loaded>
        </section>
      </div>
      <ConfirmDialog
        isOpen={asking}
        onClose={() => setAsking(false)}
        onConfirm={() => tidy.mutate()}
        title="Delete old reports?"
        message={`Reports from more than ${KEEP_DAYS} days ago are deleted for good. Who Madrona has stopped writing to stays as it is.`}
        confirmText="Delete"
        confirmStyle="danger"
      />
    </Page>
  );
}
