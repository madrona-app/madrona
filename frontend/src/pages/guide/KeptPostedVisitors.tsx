/**
 * Visitors who asked the guide to keep them posted, and what each is
 * interested in, in catalogue terms. Anyone who hasn't asked is anonymous and
 * never appears here. The visitor can read the same list about themselves.
 */

import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { ChevronDown, ChevronRight, MailCheck } from 'lucide-react';
import { VisitorInterestList } from '../../components/VisitorInterestList';
import { useOrganization } from '../../contexts/useOrganization';
import { getKeptPostedVisitor, getKeptPostedVisitors, type KeptPostedVisitors as Listed } from '../../lib/api/visitorInsights';
import { formatDateShort } from '../../lib/formatters';
import { getYourDataStrings } from '../../lib/i18n/yourDataStrings';

const PAGE = 25;
const LABELS = getYourDataStrings('en');

export function KeptPostedVisitors() {
  const [offset, setOffset] = useState(0);
  const { data, isLoading, isError } = useQuery({
    queryKey: ['kept-posted-visitors', offset],
    queryFn: () => getKeptPostedVisitors(PAGE, offset),
    placeholderData: keepPreviousData,
  });

  return (
    <section className="mt-8 rounded-lg border border-lichen bg-parchment" aria-labelledby="kept-posted-heading">
      <div className="border-b border-lichen px-5 py-3">
        <h2 id="kept-posted-heading" className="flex items-center gap-2 text-sm font-medium text-archive">
          <MailCheck className="h-4 w-4" aria-hidden="true" />
          Visitors who want to hear from you
        </h2>
        <p className="mt-1 text-xs text-archive">
          They ticked “Keep me posted”. Their interests come from the objects they scanned, opened or asked
          about, never from what they wrote to the guide.
        </p>
      </div>
      {isLoading ? (
        <p className="p-5 text-sm text-archive">Loading visitors…</p>
      ) : isError || !data ? (
        <p className="p-5 text-sm text-semantic-error">Could not load these visitors.</p>
      ) : data.total === 0 ? (
        <p className="p-5 text-sm text-archive">
          Nobody yet. Visitors can ask to be kept posted when the guide offers a summary of their visit.
        </p>
      ) : (
        <>
          <ul className="divide-y divide-lichen">
            {data.visitors.map((visitor) => <VisitorRow key={visitor.visitor_id} visitor={visitor} />)}
          </ul>
          {data.total > PAGE && (
            <div className="flex items-center justify-between border-t border-lichen px-5 py-3 text-sm text-archive">
              <span>
                {offset + 1}–{Math.min(offset + PAGE, data.total)} of {data.total.toLocaleString()}
              </span>
              <div className="flex gap-2">
                <button type="button" className="btn-secondary disabled:opacity-50" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
                  Previous
                </button>
                <button type="button" className="btn-secondary disabled:opacity-50" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>
                  Next
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}

function VisitorRow({ visitor }: { visitor: Listed['visitors'][number] }) {
  const [open, setOpen] = useState(false);
  const panelId = `visitor-${visitor.visitor_id}`;
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-start gap-3 px-5 py-3 text-left hover:bg-stone/30"
      >
        <Chevron className="mt-0.5 h-4 w-4 shrink-0 text-archive" aria-hidden="true" />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium text-ink">{visitor.display_name || visitor.email}</span>
          <span className="block text-xs text-archive">
            {visitor.display_name && `${visitor.email} · `}
            {visitor.visit_count === 1 ? '1 visit' : `${visitor.visit_count} visits`}, last {formatDateShort(visitor.last_seen_at)}
          </span>
          {!open && visitor.highlights.length > 0 && (
            <span className="mt-1.5 flex flex-wrap gap-1.5">
              {visitor.highlights.map((h) => (
                <span key={`${h.kind}:${h.label}`} className="rounded-full border border-lichen bg-parchment-warm px-2 py-0.5 text-xs text-ink">
                  {h.label}
                </span>
              ))}
            </span>
          )}
        </span>
      </button>
      {open && <div id={panelId} className="px-5 pb-4 pl-12"><Interests visitorId={visitor.visitor_id} /></div>}
    </li>
  );
}

function Interests({ visitorId }: { visitorId: string }) {
  const { activeOrganizationId } = useOrganization();
  const { data, isLoading, isError } = useQuery({
    queryKey: ['kept-posted-visitor', visitorId],
    queryFn: () => getKeptPostedVisitor(visitorId),
  });
  if (isLoading) return <p className="text-sm text-archive">Loading interests…</p>;
  if (isError || !data) return <p className="text-sm text-semantic-error">Could not load this visitor's interests.</p>;
  return (
    <>
      {data.interests.length === 0 ? (
        <p className="text-sm text-archive">No interests yet: they haven't looked at an object, or what they looked at has been deleted.</p>
      ) : (
        <VisitorInterestList
          interests={data.interests}
          labels={LABELS}
          objectHref={(id) => `/organizations/${activeOrganizationId}/collections/objects/${id}`}
        />
      )}
      {data.keep_posted_since && (
        <p className="mt-4 text-xs text-archive">Asked to be kept posted on {formatDateShort(data.keep_posted_since)}.</p>
      )}
    </>
  );
}
