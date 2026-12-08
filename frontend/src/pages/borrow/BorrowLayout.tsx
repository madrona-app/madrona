/**
 * BorrowLayout — around the pages for interlibrary loan's readers: the group's
 * name, the way about, and who is signed in.
 *
 * Route: /borrow/:orgSlug and those under it. Anyone can open them, where the
 * group has turned them on (its interlibrary loan settings).
 */
import { Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, NavLink, useLocation, useNavigate, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import DocumentTitleFromHeading from '../../components/DocumentTitleFromHeading';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { ApiError } from '../../lib/apiClient';
import { readerKeys, readerMessage, readerSignOut } from '../../lib/api/illReaders';
import { button, focusRing } from '../../components/bridge/illStyles';
import { useReader, useReaderPages } from './useReaders';

const navClass = ({ isActive }: { isActive: boolean }) =>
  `inline-flex items-center min-h-[44px] px-2 rounded text-ink underline-offset-4 hover:underline ${isActive ? 'font-semibold underline' : ''} ${focusRing}`;

export default function BorrowLayout() {
  const { orgSlug = '' } = useParams<{ orgSlug: string }>();
  const queryClient = useQueryClient();
  const { data: pages, error, isLoading } = useReaderPages(orgSlug);
  const { reader } = useReader(orgSlug);
  const home = `/borrow/${orgSlug}`;
  const { pathname } = useLocation();
  const navigate = useNavigate();

  // The app keeps the document from scrolling, so these pages scroll in this.
  const scrollRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = 0;
  }, [pathname]);

  useEffect(() => {
    const loader = document.getElementById('initial-loader');
    if (loader) {
      loader.classList.add('fade-out');
      setTimeout(() => loader.remove(), 300);
    }
  }, []);

  const [stuck, setStuck] = useState(false);
  const signOut = async () => {
    setStuck(false);
    try {
      await readerSignOut(orgSlug);
    } catch {
      setStuck(true);
      return;
    }
    // What was seen while signed in isn't left for whoever is next.
    navigate(home);
    queryClient.setQueryData(readerKeys.session(orgSlug), { reader: null });
    queryClient.removeQueries({ queryKey: readerKeys.mine(orgSlug) });
    queryClient.removeQueries({ queryKey: readerKeys.requests(orgSlug) });
  };

  const loader = <div className="flex justify-center py-20"><MadronaLoader /></div>;
  const missing = error instanceof ApiError && error.status === 404;
  return (
    <div ref={scrollRef} className="relative h-dvh overflow-y-auto bg-parchment-warm text-ink">
      <div className="min-h-full flex flex-col">
        <a href="#main-content"
          className={`sr-only focus-visible:not-sr-only focus-visible:absolute focus-visible:top-2 focus-visible:left-2 focus-visible:z-50 focus-visible:px-4 focus-visible:py-2 focus-visible:bg-parchment focus-visible:rounded ${focusRing}`}>
          Skip to main content
        </a>
        {pages && (
          <header className="bg-parchment border-b border-lichen">
            <div className="max-w-6xl mx-auto px-4 py-2 flex flex-wrap items-center justify-between gap-x-6 gap-y-1">
              <Link to={home} className={`font-serif text-xl text-forest rounded py-2 ${focusRing}`}>{pages.name}</Link>
              <nav aria-label="Main" className="flex flex-wrap items-center gap-x-4">
                <NavLink to={home} end className={navClass}>Search</NavLink>
                <NavLink to={`${home}/mine`} className={navClass}>My requests</NavLink>
                {pages.library_catalog && <NavLink to={`/c/${orgSlug}/library`} className={navClass}>Library catalog</NavLink>}
              </nav>
              {reader && (
                <div className="flex flex-wrap items-center gap-3 text-sm">
                  <p>Signed in as {reader.name ?? reader.card}</p>
                  <button type="button" onClick={() => void signOut()} className={button.tertiary}>Sign out</button>
                  {stuck && <p role="alert" className="text-semantic-error">You’re still signed in. Try again.</p>}
                </div>
              )}
            </div>
          </header>
        )}
        <main id="main-content" tabIndex={-1} className="flex-1 w-full max-w-6xl mx-auto px-4 py-6 focus:outline-none">
          {isLoading && loader}
          {pages && <Suspense fallback={loader}><DocumentTitleFromHeading suffix={pages.name} /></Suspense>}
          {error && (
            <div className="max-w-xl mx-auto py-16">
              <h1 className="text-2xl font-semibold mb-2">{missing ? 'There’s nothing here' : 'Something went wrong'}</h1>
              <p>{missing ? 'Check the address, or ask your library for it.' : readerMessage(error)}</p>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
