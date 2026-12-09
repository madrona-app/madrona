/**
 * The way to a patron's account from every page of the public catalog: a link
 * to sign in, or who is signed in and a link to their account. Nothing while
 * the library doesn't offer accounts there.
 *
 * Signing in remembers the page it was asked for on, so the patron comes back
 * to the search or record they were looking at.
 */
import { Link, useLocation } from 'react-router-dom';
import { CircleUserRound } from 'lucide-react';
import { useLibraryPatronSession } from './useLibraryPatronSession';
import { patronPath, rememberReturn } from './patronText';

const base = 'inline-flex items-center gap-2 min-h-[44px] rounded underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2';
const TONES = {
  /** On the page. */
  page: { text: 'text-archive', link: 'text-copper-dark hover:text-ink focus-visible:ring-bark/30' },
  /** On the catalog's dark band. */
  band: {
    text: 'text-parchment',
    link: 'text-parchment hover:no-underline focus-visible:ring-parchment focus-visible:ring-offset-forest',
  },
};

export function CatalogAccountLink({ orgSlug, tone = 'page' }: { orgSlug: string; tone?: keyof typeof TONES }) {
  const { pathname, search } = useLocation();
  const { enabled, patron } = useLibraryPatronSession(orgSlug);
  if (!enabled) return null;
  const { text, link } = TONES[tone];
  return (
    <nav aria-label="Your library account" className="flex flex-wrap items-center gap-x-4 text-sm">
      {patron ? (
        <>
          <span className={text}>Signed in as {patron.display_name}</span>
          <Link to={patronPath(orgSlug, 'account')} className={`${base} ${link}`}>
            <CircleUserRound size={18} aria-hidden="true" />
            My account
          </Link>
        </>
      ) : (
        <Link
          to={patronPath(orgSlug, 'sign-in')}
          onClick={() => rememberReturn(orgSlug, pathname + search)}
          className={`${base} ${link}`}
        >
          <CircleUserRound size={18} aria-hidden="true" />
          Sign in to your account
        </Link>
      )}
    </nav>
  );
}
