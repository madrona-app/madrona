/**
 * The visit summary and erasing, as the guide offers them: an offer after the
 * guide's first answer, and three lasting actions under the conversation:
 * "Email me this visit", what is kept about them, and "Delete my data".
 * Shared by the floating widget and the full-page guide.
 */

import { useCallback, useState } from 'react';
import { Link } from 'react-router-dom';
import { Mail } from 'lucide-react';
import { eraseVisitorData } from '../../../lib/visitorSession';
import type { VisitStrings } from '../../../lib/i18n/visitStrings';

export function VisitSummaryOffer({ strings, onYes, onNo }: { strings: VisitStrings; onYes: () => void; onNo: () => void }) {
  return (
    <div className="rounded-lg border border-lichen bg-parchment-warm px-3 py-2.5 text-sm text-ink" role="group" aria-label={strings.offerTitle}>
      <p className="flex items-center gap-2">
        <Mail size={14} className="shrink-0 text-bark" aria-hidden="true" />
        {strings.offerTitle}
      </p>
      <div className="mt-2 flex gap-2">
        <button
          type="button"
          onClick={onYes}
          className="rounded px-3 py-1 text-xs font-medium text-parchment"
          style={{ backgroundColor: 'var(--c-primary, #1F3A2E)' }}
        >
          {strings.offerYes}
        </button>
        <button type="button" onClick={onNo} className="rounded px-3 py-1 text-xs text-archive hover:text-ink">
          {strings.offerNo}
        </button>
      </div>
    </div>
  );
}

interface GuideVisitFooterProps {
  orgSlug: string;
  strings: VisitStrings;
  onEmail: () => void;
  /** Called after the server has erased; clear the chat and start afresh. */
  onErased: () => void;
}

export function GuideVisitFooter({ orgSlug, strings, onEmail, onErased }: GuideVisitFooterProps) {
  const [confirming, setConfirming] = useState(false);
  const [erasing, setErasing] = useState(false);
  const [status, setStatus] = useState<{ text: string; failed: boolean } | null>(null);

  const erase = useCallback(async () => {
    setErasing(true);
    try {
      await eraseVisitorData(orgSlug);
      onErased();
      setStatus({ text: strings.deleted, failed: false });
    } catch {
      setStatus({ text: strings.errorGeneric, failed: true });
    } finally {
      setErasing(false);
      setConfirming(false);
    }
  }, [orgSlug, onErased, strings]);

  const link = 'text-xs text-archive underline-offset-2 hover:text-ink hover:underline';

  if (confirming) {
    return (
      <div className="px-3 py-2 text-xs text-ink" role="alertdialog" aria-label={strings.deleteMyData}>
        <p>{strings.deleteConfirm}</p>
        <div className="mt-2 flex gap-2">
          <button
            type="button"
            onClick={erase}
            disabled={erasing}
            className="rounded bg-semantic-error px-3 py-1 font-medium text-parchment disabled:opacity-50"
          >
            {strings.deleteYes}
          </button>
          <button type="button" onClick={() => setConfirming(false)} className="rounded px-3 py-1 text-archive hover:text-ink">
            {strings.deleteCancel}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="px-3 py-1.5">
      <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1">
        <button type="button" onClick={onEmail} className={link}>{strings.emailMyVisit}</button>
        <span className="text-xs text-lichen" aria-hidden="true">·</span>
        <Link to={`/c/${orgSlug}/guide/your-data`} className={`${link} no-underline`}>{strings.yourData}</Link>
        <span className="text-xs text-lichen" aria-hidden="true">·</span>
        <button type="button" onClick={() => { setStatus(null); setConfirming(true); }} className={link}>
          {strings.deleteMyData}
        </button>
      </div>
      {status && (
        <p role="status" className={`mt-1 text-center text-xs ${status.failed ? 'text-semantic-error' : 'text-archive'}`}>
          {status.text}
        </p>
      )}
    </div>
  );
}
