/**
 * Where the link in a visit summary leads: stop emails, or erase everything
 * the museum keeps about the visitor, from any device.
 *
 * Public route /c/:orgSlug/guide/your-data#v=<visitor id>&k=<key>. The key is
 * after the #, so it never reaches a server log; the server checks it.
 * Nothing happens until the visitor presses a button, so a mail scanner that
 * opens the link changes nothing. The page works with the guide or the public
 * site switched off, so a visitor can always take their data back.
 */

import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getDiscoverInfo } from '../../lib/api';
import { eraseByLink, forgetVisitor, GuideRequestError, stopEmailsByLink } from '../../lib/visitorSession';

type Outcome = 'stopped' | 'erased' | 'invalid' | 'failed';

function readLink(): { visitorId: string; key: string } | null {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''));
  const visitorId = params.get('v');
  const key = params.get('k');
  return visitorId && key ? { visitorId, key } : null;
}

const MESSAGES: Record<Outcome, string> = {
  stopped: "Done. You won't get any more emails from the guide.",
  erased: 'Done. Everything from your visits has been deleted.',
  invalid: "This link isn't valid. Open it from your summary email.",
  failed: 'Something went wrong. Please try again.',
};

export function GuideYourDataPage() {
  const { orgSlug = '' } = useParams<{ orgSlug: string }>();
  const [link] = useState(readLink);
  const [confirmingErase, setConfirmingErase] = useState(false);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(link ? null : 'invalid');

  useEffect(() => {
    const loader = document.getElementById('initial-loader');
    if (loader) {
      loader.classList.add('fade-out');
      setTimeout(() => loader.remove(), 300);
    }
  }, []);

  // The museum's name, if its public site is on; the page works without it.
  const { data: info } = useQuery({
    queryKey: ['discover-info', orgSlug],
    queryFn: () => getDiscoverInfo(orgSlug),
    enabled: !!orgSlug,
    retry: false,
  });
  const museum = info?.organization_name || 'this museum';

  const act = async (what: 'stop' | 'erase') => {
    if (!link) return;
    setBusy(true);
    try {
      if (what === 'stop') {
        await stopEmailsByLink(orgSlug, link.visitorId, link.key);
        setOutcome('stopped');
      } else {
        await eraseByLink(orgSlug, link.visitorId, link.key);
        forgetVisitor(orgSlug);
        setOutcome('erased');
      }
    } catch (err) {
      setOutcome(err instanceof GuideRequestError && err.status === 403 ? 'invalid' : 'failed');
    } finally {
      setBusy(false);
      setConfirmingErase(false);
    }
  };

  const done = outcome === 'erased' || outcome === 'invalid';

  return (
    <main className="mx-auto flex min-h-dvh max-w-md flex-col justify-center gap-5 bg-parchment px-6 py-10 text-ink">
      <h1 className="text-xl font-semibold">Your data at {museum}</h1>
      {!done && (
        <p className="text-sm text-archive">
          You asked the gallery guide for a summary of a visit. Here you can stop emails, or delete
          everything {museum} keeps from your visits: what you looked at, your conversations with the
          guide, and your email address.
        </p>
      )}
      {outcome && (
        <p role="status" className={`text-sm ${outcome === 'failed' || outcome === 'invalid' ? 'text-semantic-error' : 'text-ink'}`}>
          {MESSAGES[outcome]}
        </p>
      )}
      {!done && (
        <div className="flex flex-col gap-3">
          {outcome !== 'stopped' && (
            <button
              type="button"
              disabled={busy}
              onClick={() => act('stop')}
              className="rounded border border-lichen px-4 py-2 text-sm font-medium text-ink hover:bg-stone disabled:opacity-50"
            >
              Stop emails
            </button>
          )}
          {confirmingErase ? (
            <div className="rounded border border-semantic-error/40 p-3 text-sm" role="alertdialog" aria-label="Delete everything">
              <p>This deletes everything {museum} keeps from your visits. It can't be undone.</p>
              <div className="mt-3 flex gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => act('erase')}
                  className="rounded bg-semantic-error px-4 py-2 font-medium text-parchment disabled:opacity-50"
                >
                  Delete everything
                </button>
                <button type="button" onClick={() => setConfirmingErase(false)} className="rounded px-4 py-2 text-archive hover:text-ink">
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={() => setConfirmingErase(true)}
              className="rounded border border-semantic-error/40 px-4 py-2 text-sm font-medium text-semantic-error hover:bg-semantic-error/10 disabled:opacity-50"
            >
              Delete everything
            </button>
          )}
        </div>
      )}
    </main>
  );
}

export default GuideYourDataPage;
