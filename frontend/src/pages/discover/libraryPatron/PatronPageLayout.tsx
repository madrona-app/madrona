import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Helmet } from 'react-helmet-async';
import { getDiscoverInfo } from '../../../lib/api';
import { CollectionSiteShell } from '../components/CollectionSiteShell';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import { useLibraryPatronSession } from './useLibraryPatronSession';
import { PATRON_LINK_CLASS } from './patronText';

/**
 * Portal chrome for the library patron pages. While the library doesn't take
 * requests from its catalog, the page says so instead.
 */
export function PatronPageLayout({ orgSlug, title, children }: {
  orgSlug: string;
  /** Page name for the document title. */
  title: string;
  children: (session: ReturnType<typeof useLibraryPatronSession>) => ReactNode;
}) {
  const { data: info } = useQuery({
    queryKey: ['discover-info', orgSlug],
    queryFn: () => getDiscoverInfo(orgSlug),
    enabled: !!orgSlug,
  });
  const session = useLibraryPatronSession(orgSlug);

  return (
    <CollectionSiteShell info={info} orgSlug={orgSlug}>
      <Helmet>
        <title>{[title, info?.organization_name].filter(Boolean).join(' | ')}</title>
        <meta name="robots" content="noindex" />
      </Helmet>
      <main className="max-w-4xl mx-auto px-4 py-10">
        {session.isLoading ? (
          <div className="flex items-center justify-center py-20"><MadronaLoader /></div>
        ) : !session.enabled ? (
          <>
            <h1 className="font-serif text-3xl font-light text-ink mb-4">Requests are not available</h1>
            <p className="text-ink mb-4">This library doesn&apos;t take requests from its online catalog. Ask at the library.</p>
            <Link to={`/c/${orgSlug}/library`} className={PATRON_LINK_CLASS}>Back to the library catalog</Link>
          </>
        ) : (
          children(session)
        )}
      </main>
    </CollectionSiteShell>
  );
}
