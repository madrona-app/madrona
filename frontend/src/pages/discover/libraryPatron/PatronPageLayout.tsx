import { useEffect, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Helmet } from 'react-helmet-async';
import { getDiscoverInfo } from '../../../lib/api';
import { CollectionSiteShell } from '../components/CollectionSiteShell';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { useLibraryPatronSession } from './useLibraryPatronSession';
import { PATRON_LINK_CLASS } from './patronText';

/**
 * Portal chrome for the library patron pages. While the library doesn't let
 * patrons sign in to its catalog, the page says so instead. The page the
 * emailed link opens is loaded on its own, so this takes the page's first
 * loader away, as every portal page does.
 */
export function PatronPageLayout({ orgSlug, title, children }: {
  orgSlug: string;
  /** Page name, for the document title and the way back to the catalog. */
  title: string;
  children: (session: ReturnType<typeof useLibraryPatronSession>) => ReactNode;
}) {
  const { data: info } = useQuery({
    queryKey: ['discover-info', orgSlug],
    queryFn: () => getDiscoverInfo(orgSlug),
    enabled: !!orgSlug,
  });
  const session = useLibraryPatronSession(orgSlug);

  useEffect(() => {
    const loader = document.getElementById('initial-loader');
    if (loader) {
      loader.classList.add('fade-out');
      setTimeout(() => loader.remove(), 300);
    }
  }, []);

  return (
    <CollectionSiteShell info={info} orgSlug={orgSlug}>
      <Helmet>
        <title>{[title, info?.organization_name].filter(Boolean).join(' | ')}</title>
        <meta name="robots" content="noindex" />
      </Helmet>
      <main id="main-content" tabIndex={-1} className="max-w-4xl mx-auto px-4 py-8 focus:outline-none">
        <nav aria-label="Breadcrumb" className="text-sm mb-4">
          <ol className="flex flex-wrap gap-2 text-archive">
            <li><Link to={`/c/${orgSlug}/library`} className={PATRON_LINK_CLASS}>Library catalog</Link></li>
            <li aria-current="page"><span aria-hidden="true">/ </span>{title}</li>
          </ol>
        </nav>
        {session.isLoading ? (
          <div className="flex items-center justify-center py-20"><MadronaLoader /></div>
        ) : !session.enabled ? (
          <>
            <h1 className="font-serif text-3xl font-light text-ink mb-4">Library accounts are not available</h1>
            <p className="text-ink mb-4">
              This library doesn&apos;t offer accounts in its online catalog. Ask at the library about your loans,
              holds and requests.
            </p>
            <Link to={`/c/${orgSlug}/library`} className={PATRON_LINK_CLASS}>Back to the library catalog</Link>
          </>
        ) : (
          children(session)
        )}
      </main>
    </CollectionSiteShell>
  );
}
