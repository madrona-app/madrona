/**
 * LibraryPatronWelcomePage — where the emailed sign-in link lands.
 *
 * Route: /c/:orgSlug/library/patron/welcome#token=…
 *
 * The token is in the URL fragment, which the browser never sends to a
 * server. It is read once, removed from the address bar (and so from
 * history), and exchanged for a session cookie.
 */
import { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { exchangeLibraryPatronSignInLink, type LibraryPatronIdentity } from '../../../lib/api/discoverLibraryPatron';
import { PatronPageLayout } from './PatronPageLayout';
import { patronSessionKey } from './useLibraryPatronSession';
import { PATRON_LINK_CLASS, patronPath, takeReturn } from './patronText';

type ExchangeState =
  | { kind: 'working' }
  | { kind: 'done'; patron: LibraryPatronIdentity; back: string | null }
  | { kind: 'failed'; message: string };

const MISSING_TOKEN = 'This page needs the sign-in link from your email. Open the link again, or request a new one.';
const NOT_ACCEPTED = 'This sign-in link is not valid. It may have been used already or expired. Request a new one.';

function tokenFromHash(): string | null {
  return new URLSearchParams(window.location.hash.replace(/^#/, '')).get('token');
}

function clearHash() {
  if (window.location.hash) {
    window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search);
  }
}

export default function LibraryPatronWelcomePage() {
  const { orgSlug = '' } = useParams<{ orgSlug: string }>();
  return (
    <PatronPageLayout orgSlug={orgSlug} title="Sign in">
      {() => <Exchange orgSlug={orgSlug} />}
    </PatronPageLayout>
  );
}

function Exchange({ orgSlug }: { orgSlug: string }) {
  const queryClient = useQueryClient();
  const [token] = useState(tokenFromHash);
  const [state, setState] = useState<ExchangeState>(() =>
    token ? { kind: 'working' } : { kind: 'failed', message: MISSING_TOKEN });
  const started = useRef(false);
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    // Out of the address bar (and history) before anything else happens.
    clearHash();
    if (!token) return;
    exchangeLibraryPatronSignInLink(orgSlug, token)
      .then((patron) => {
        // The session as it is now, with the patron signed in.
        void queryClient.invalidateQueries({ queryKey: patronSessionKey(orgSlug) });
        setState({ kind: 'done', patron, back: takeReturn(orgSlug) });
      })
      .catch(() => setState({ kind: 'failed', message: NOT_ACCEPTED }));
  }, [orgSlug, queryClient, token]);

  useEffect(() => {
    if (state.kind !== 'working') headingRef.current?.focus();
  }, [state.kind]);

  if (state.kind === 'working') {
    return (
      <>
        <h1 className="font-serif text-3xl font-light text-ink mb-4">Signing you in</h1>
        <p role="status" className="text-ink">Checking your sign-in link…</p>
      </>
    );
  }
  if (state.kind === 'failed') {
    return (
      <>
        <h1 ref={headingRef} tabIndex={-1} className="font-serif text-3xl font-light text-ink mb-4 focus:outline-none">
          Sign-in link not accepted
        </h1>
        <p className="text-ink mb-4">{state.message}</p>
        <Link to={patronPath(orgSlug, 'sign-in')} className={PATRON_LINK_CLASS}>Request a new sign-in link</Link>
      </>
    );
  }
  return (
    <>
      <h1 ref={headingRef} tabIndex={-1} className="font-serif text-3xl font-light text-ink mb-4 focus:outline-none">
        You are signed in
      </h1>
      <p className="text-ink mb-4">Welcome, {state.patron.display_name}.</p>
      <ul className="flex flex-col gap-2">
        {state.back && (
          <li>
            <Link to={state.back} className={PATRON_LINK_CLASS}>
              {state.back.includes('/library?') ? 'Back to your search' : 'Back to the item you were looking at'}
            </Link>
          </li>
        )}
        <li><Link to={patronPath(orgSlug, 'account')} className={PATRON_LINK_CLASS}>Go to my account</Link></li>
        <li><Link to={`/c/${orgSlug}/library`} className={PATRON_LINK_CLASS}>Search the library catalog</Link></li>
      </ul>
    </>
  );
}
