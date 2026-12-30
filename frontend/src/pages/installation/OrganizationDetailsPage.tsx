import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { apiFetch } from '../../lib/apiClient';
import { getTimezones } from '../../lib/api';
import { formatDateTime } from '@/lib/formatters';
import { useAuth } from '../../hooks/useAuth';
import { useToast } from '../../contexts/ToastContext';
import { SlideOver } from '../../components/ui/SlideOver';
import { Panel } from '../../components/installation/parts';
import { bytes, message } from '../../components/installation/text';
import type { Organization, OrganizationNotice } from './api';
import { OrganizationPage } from './OrganizationPage';

const label = 'flex flex-col gap-1 text-sm text-ink';
const hint = 'text-xs text-archive';

interface Draft {
  name: string;
  slug: string;
  status: string;
  timezone: string;
  limit: string;
  noticeText: string;
  links: { label: string; url: string }[];
}

function draftOf(o: Organization): Draft {
  return {
    name: o.name,
    slug: o.slug,
    status: o.organization_status,
    timezone: o.timezone ?? '',
    limit: String(o.storage.limit_gb),
    noticeText: o.notice?.text ?? '',
    links: o.notice?.links ?? [],
  };
}

function noticeOf(d: Draft): OrganizationNotice | null {
  const text = d.noticeText.trim();
  if (!text) return null;
  return { text, links: d.links.filter((l) => l.label.trim() && l.url.trim()) };
}

/** Only what was changed, so that a save doesn't undo someone else's. */
function changesOf(o: Organization, d: Draft): Record<string, unknown> {
  const was = draftOf(o);
  const changes: Record<string, unknown> = {};
  if (d.name.trim() !== was.name) changes.name = d.name.trim();
  if (d.slug.trim() !== was.slug) changes.slug = d.slug.trim();
  if (d.status !== was.status) changes.status = d.status;
  if (d.timezone !== was.timezone) changes.timezone = d.timezone;
  if (JSON.stringify(noticeOf(d)) !== JSON.stringify(noticeOf(was))) changes.notice = noticeOf(d);
  return changes;
}

function Details({ organization }: { organization: Organization }) {
  const queryClient = useQueryClient();
  const { activeOrganizationId } = useAuth();
  const { showToast } = useToast();
  const [draft, setDraft] = useState(() => draftOf(organization));
  const set = (to: Partial<Draft>) => setDraft((d) => ({ ...d, ...to }));
  const timezones = useQuery({ queryKey: ['timezones'], queryFn: () => getTimezones(true), staleTime: Infinity });

  const changes = changesOf(organization, draft);
  const limitChanged = draft.limit !== draftOf(organization).limit;
  const path = `/platform/organizations/${organization.organization_id}`;
  const save = useMutation({
    mutationFn: async () => {
      if (Object.keys(changes).length) await apiFetch(path, { method: 'PUT', body: JSON.stringify(changes) });
      if (limitChanged) {
        await apiFetch(`${path}/storage`, {
          method: 'PUT',
          body: JSON.stringify({ storage_limit_gb: draft.limit === '' ? null : Number(draft.limit) }),
        });
      }
    },
    onSuccess: () => showToast({ type: 'success', title: 'Saved' }),
    // The first of the two may have been saved when the second wasn't.
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['installation'] }),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };

  const { storage } = organization;
  const zones = timezones.data?.timezones ?? [];
  const closing = draft.status !== 'active' && organization.organization_status === 'active';

  return (
    <form onSubmit={submit} className="space-y-4">
      <Panel title="The organization">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className={label}>
            Name
            <input required className="input" value={draft.name} maxLength={200} onChange={(e) => set({ name: e.target.value })} />
          </label>
          <label className={label}>
            Short name
            <input
              required
              className="input"
              value={draft.slug}
              pattern="[a-z0-9]+(-[a-z0-9]+)*"
              title="Small letters, numbers and single hyphens"
              aria-describedby="organization-slug"
              onChange={(e) => set({ slug: e.target.value })}
            />
            <span id="organization-slug" className={hint}>In the address of its public site: links to the old address stop working.</span>
          </label>
          <label className={label}>
            Time zone
            <select className="input" value={draft.timezone} onChange={(e) => set({ timezone: e.target.value })}>
              {!draft.timezone && <option value="">Not set</option>}
              {draft.timezone && !zones.includes(draft.timezone) && <option value={draft.timezone}>{draft.timezone}</option>}
              {zones.map((zone) => <option key={zone} value={zone}>{zone.replace(/_/g, ' ')}</option>)}
            </select>
          </label>
          <label className={label}>
            Status
            <select className="input" value={draft.status} aria-describedby="organization-status" onChange={(e) => set({ status: e.target.value })}>
              <option value="active">In use</option>
              <option value="suspended">Suspended</option>
              <option value="inactive">Not in use</option>
              {draft.status === 'pending' && <option value="pending">Being set up</option>}
            </select>
            <span id="organization-status" className={closing ? 'text-xs text-semantic-error' : hint}>
              {closing && organization.organization_id === activeOrganizationId
                ? 'This is the organization you are signed in to: you would be shut out of it too.'
                : 'Unless it is in use, nobody in it can open it and its public site is closed. Its records are kept.'}
            </span>
          </label>
        </div>
      </Panel>

      <Panel
        title="Storage"
        intro={storage.metered_at ? `Measured ${formatDateTime(storage.metered_at)}.` : 'Measured every night.'}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <dl className="grid grid-cols-2 gap-y-1 text-sm">
            {[
              ['Files', storage.media_bytes],
              ['Records', storage.db_bytes],
              ['Search', storage.search_bytes],
              ['All together', storage.total_used_bytes],
            ].map(([name, size]) => (
              <div key={name} className="contents">
                <dt className="text-archive">{name}</dt>
                <dd className="text-right tabular-nums text-ink">{bytes(Number(size))}</dd>
              </div>
            ))}
          </dl>
          <label className={label}>
            Limit in GB
            <input
              type="number"
              min={0}
              step={1}
              className="input"
              value={draft.limit}
              aria-describedby="organization-limit"
              onChange={(e) => set({ limit: e.target.value })}
            />
            <span id="organization-limit" className={hint}>Uploads are refused once it&apos;s reached. Left empty, it goes back to the usual 10,240.</span>
          </label>
        </div>
      </Panel>

      <Panel title="Notice" intro="Shown across the top of every page to everyone in this organization, until you take it away.">
        <div className="space-y-3">
          <label className={label}>
            Text
            <textarea
              className="input"
              rows={2}
              maxLength={300}
              value={draft.noticeText}
              placeholder="Madrona will be offline on Saturday from 8 to 9 in the morning."
              onChange={(e) => set({ noticeText: e.target.value })}
            />
          </label>
          {draft.noticeText.trim() && (
            <>
              {draft.links.map((link, i) => {
                const change = (to: Partial<typeof link>) => set({ links: draft.links.map((l, j) => (j === i ? { ...l, ...to } : l)) });
                return (
                  <div key={i} className="flex flex-wrap items-end gap-3">
                    <label className={`${label} flex-1`}>
                      Link {i + 1}: words
                      <input required className="input" maxLength={60} value={link.label} onChange={(e) => change({ label: e.target.value })} />
                    </label>
                    <label className={`${label} flex-1`}>
                      Link {i + 1}: address
                      <input required type="url" className="input" value={link.url} placeholder="https://" onChange={(e) => change({ url: e.target.value })} />
                    </label>
                    <button type="button" className="btn-tertiary h-10" aria-label={`Remove link ${i + 1}`} onClick={() => set({ links: draft.links.filter((_, j) => j !== i) })}>
                      Remove
                    </button>
                  </div>
                );
              })}
              {draft.links.length < 3 && (
                <button type="button" className="btn-tertiary" onClick={() => set({ links: [...draft.links, { label: '', url: '' }] })}>
                  Add a link
                </button>
              )}
            </>
          )}
        </div>
      </Panel>

      {save.isError && <p role="alert" className="text-sm text-semantic-error">{message(save.error, 'It could not be saved.')}</p>}
      <button type="submit" className="btn-primary" disabled={save.isPending || (!limitChanged && Object.keys(changes).length === 0)}>
        {save.isPending ? 'Saving…' : 'Save'}
      </button>
    </form>
  );
}

function Delete({ organization }: { organization: Organization }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { activeOrganizationId } = useAuth();
  const { showToast } = useToast();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState('');
  const remove = useMutation({
    mutationFn: () => apiFetch(`/platform/organizations/${organization.organization_id}?confirm=true`, { method: 'DELETE' }),
    onSuccess: () => {
      showToast({ type: 'success', title: `${organization.name} was deleted` });
      navigate('/organizations');
      queryClient.invalidateQueries({ queryKey: ['installation'] });
    },
  });
  const mine = organization.organization_id === activeOrganizationId;
  const close = () => {
    setOpen(false);
    setTyped('');
    remove.reset();
  };

  return (
    <Panel
      title="Delete"
      className="mt-8"
      intro={
        mine
          ? 'You are signed in to this organization. Switch to another one to delete it.'
          : 'Deletes its records, files’ details, people’s access and public site for good. To stop its use and keep everything, suspend it instead.'
      }
    >
      <button type="button" className="btn-danger" disabled={mine} onClick={() => setOpen(true)}>Delete this organization</button>
      <SlideOver isOpen={open} onClose={close} title={`Delete ${organization.name}?`}>
        <form
          className="space-y-4 p-1 text-sm text-ink"
          onSubmit={(e) => {
            e.preventDefault();
            remove.mutate();
          }}
        >
          <p>
            This can&apos;t be undone. Everything in it goes: its records, its loans and reports, and the access of
            the {organization.user_count.toLocaleString()} {organization.user_count === 1 ? 'person' : 'people'} in it.
          </p>
          <label className={label}>
            Type its name, {organization.name}, to go ahead
            <input className="input" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} />
          </label>
          {remove.isError && <p role="alert" className="text-semantic-error">{message(remove.error, 'It could not be deleted.')}</p>}
          <div className="flex gap-2">
            <button type="submit" className="btn-danger" disabled={typed.trim() !== organization.name.trim() || remove.isPending}>
              {remove.isPending ? 'Deleting…' : 'Delete for good'}
            </button>
            <button type="button" className="btn-tertiary" onClick={close}>Keep it</button>
          </div>
        </form>
      </SlideOver>
    </Panel>
  );
}

export default function OrganizationDetailsPage() {
  return (
    <OrganizationPage>
      {(organization) => (
        <div className="max-w-3xl">
          <Details key={organization.organization_id} organization={organization} />
          <Delete organization={organization} />
        </div>
      )}
    </OrganizationPage>
  );
}
