/**
 * What the museum keeps from a visitor's visits: what they seem interested in
 * and who can see it, with buttons to stop emails or erase everything.
 *
 * Public route /c/:orgSlug/guide/your-data, reached two ways:
 *  - from the guide, for the visitor this browser knows;
 *  - from a summary email, on any device, with #v=<visitor id>&k=<key>. The
 *    key is after the #, so it never reaches a server log; the server checks it.
 *
 * Opening the page only reads. Nothing changes until the visitor presses a
 * button, so a mail scanner that opens the link changes nothing. The page
 * works with the guide or the public site switched off, so a visitor can
 * always see their data and take it back.
 */

import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { VisitorInterestList } from '../../components/VisitorInterestList';
import { getDiscoverInfo } from '../../lib/api';
import { useLocale } from '../../lib/i18n/useLocale';
import { getYourDataStrings } from '../../lib/i18n/yourDataStrings';
import {
  eraseByLink,
  eraseVisitorData,
  forgetVisitor,
  GuideRequestError,
  readOwnData,
  stopEmails,
  visitorInThisBrowser,
  type VisitorSelf,
} from '../../lib/visitorSession';

type Outcome = 'stopped' | 'erased' | 'invalid' | 'failed';

/** The email link if there is one, else the visitor this browser knows. */
function whoIsAsking(orgSlug: string): VisitorSelf | null {
  const hash = window.location.hash.replace(/^#/, '');
  if (!hash) return visitorInThisBrowser(orgSlug);
  const params = new URLSearchParams(hash);
  const visitorId = params.get('v');
  const key = params.get('k');
  return visitorId && key ? { visitorId, key } : null;
}

export function GuideYourDataPage() {
  const { orgSlug = '' } = useParams<{ orgSlug: string }>();
  const { locale } = useLocale();
  const strings = getYourDataStrings(locale);
  const [self] = useState(() => whoIsAsking(orgSlug));
  const [confirmingErase, setConfirmingErase] = useState(false);
  const [busy, setBusy] = useState(false);
  const [acted, setActed] = useState<Outcome | null>(null);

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
  const museum = info?.organization_name || strings.thisMuseum;

  const own = useQuery({
    queryKey: ['visitor-own-data', orgSlug, self],
    queryFn: () => readOwnData(orgSlug, self!),
    enabled: !!self,
    retry: false,
    refetchOnWindowFocus: false,
    gcTime: 0, // don't keep a visitor's data around after they leave the page
  });

  const refused = own.error instanceof GuideRequestError && own.error.status === 403;
  const outcome = acted ?? (!self || refused ? 'invalid' : null);
  const nothingKept = own.data?.kept === false;
  const done = outcome === 'erased' || outcome === 'invalid' || nothingKept;
  const keptPosted = !!own.data?.keep_posted && outcome !== 'stopped';
  // A link proves an email was asked for; in the guide, only offer what applies.
  const canStop = outcome !== 'stopped' && !!self && ('key' in self || keptPosted);

  // Shown beside the buttons while there are any: the list above them is long.
  const message = outcome ? (
    <p role="status" className={`text-sm ${outcome === 'failed' || outcome === 'invalid' ? 'text-semantic-error' : 'text-ink'}`}>
      {strings[outcome]}
    </p>
  ) : nothingKept && <p role="status" className="text-sm">{strings.nothingKept}</p>;

  const act = async (what: 'stop' | 'erase') => {
    if (!self) return;
    setBusy(true);
    try {
      if (what === 'stop') {
        await stopEmails(orgSlug, self);
        setActed('stopped');
      } else {
        if ('key' in self) {
          await eraseByLink(orgSlug, self.visitorId, self.key);
          forgetVisitor(orgSlug);
        } else {
          await eraseVisitorData(orgSlug);
        }
        setActed('erased');
      }
    } catch (err) {
      setActed(err instanceof GuideRequestError && err.status === 403 ? 'invalid' : 'failed');
    } finally {
      setBusy(false);
      setConfirmingErase(false);
    }
  };

  return (
    // The app's body doesn't scroll, so the page must: the buttons are below the list.
    <div className="h-dvh overflow-y-auto bg-parchment">
      <main lang={locale} className="mx-auto flex min-h-full max-w-md flex-col justify-center gap-5 px-6 py-10 text-ink">
        <h1 className="text-xl font-semibold">{strings.title(museum)}</h1>
        {!done && <p className="text-sm text-archive">{strings.intro}</p>}
        {done && message}
        {!done && (
          <section aria-labelledby="your-interests" className="rounded border border-lichen bg-parchment-warm p-4">
            <h2 id="your-interests" className="text-sm font-semibold">{strings.interestsTitle}</h2>
            {own.data ? (
              <>
                <p className="mt-1 mb-4 text-xs text-archive">{strings.interestsFrom}</p>
                {own.data.interests.length > 0 ? (
                  <VisitorInterestList
                    interests={own.data.interests}
                    labels={strings}
                    objectHref={info ? (id) => `/c/${orgSlug}/objects/${id}` : undefined}
                  />
                ) : (
                  <p className="text-sm">{strings.noInterests}</p>
                )}
                <p className="mt-4 text-xs text-archive">
                  {keptPosted ? strings.seenByStaff : strings.notSeenByStaff}{' '}
                  {strings.howLong(own.data.history_months)}
                </p>
              </>
            ) : (
              <p className="mt-1 text-sm text-archive">{own.isError ? strings.loadFailed : strings.loading}</p>
            )}
          </section>
        )}
        {!done && (
          <div className="flex flex-col gap-3">
            {message}
            {canStop && (
              <button
                type="button"
                disabled={busy}
                onClick={() => act('stop')}
                className="rounded border border-lichen px-4 py-2 text-sm font-medium text-ink hover:bg-stone disabled:opacity-50"
              >
                {strings.stopEmails}
              </button>
            )}
            {confirmingErase ? (
              <div className="rounded border border-semantic-error/40 p-3 text-sm" role="alertdialog" aria-label={strings.deleteAll}>
                <p>{strings.deleteConfirm}</p>
                <div className="mt-3 flex gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => act('erase')}
                    className="rounded bg-semantic-error px-4 py-2 font-medium text-parchment disabled:opacity-50"
                  >
                    {strings.deleteAll}
                  </button>
                  <button type="button" onClick={() => setConfirmingErase(false)} className="rounded px-4 py-2 text-archive hover:text-ink">
                    {strings.cancel}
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
                {strings.deleteAll}
              </button>
            )}
          </div>
        )}
      </main>
    </div>
  );
}

export default GuideYourDataPage;
