/**
 * LibraryRecordPublicPage — one record in the Library public catalog.
 *
 * Route: /c/:orgSlug/library/:recordId
 *
 * The description, its names and subjects (each a search of the catalog),
 * the copies the library holds and whether they are available, with their
 * published photographs, notes about the library's copies (provenance,
 * binding), and its published images. Hidden records answer 404; hidden
 * holdings and staff-only notes are not sent at all
 * (routers/discover_library.py).
 *
 * Where the library takes requests from its catalog, each copy on the shelf
 * can be requested for the reading room: signed-in patrons get a short form,
 * others a link to sign in (libraryPatron/RequestCopy). Where it takes holds,
 * a signed-in patron can place one on the title, or, where the copies are
 * volumes of a set, on one volume (libraryPatron/HoldTitle).
 */
import { useEffect, useId } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Helmet } from 'react-helmet-async';
import { CircleCheck, Clock } from 'lucide-react';
import { getDiscoverInfo } from '../../lib/api/discover';
import { getPublicLibraryRecord, type PublicLibraryItem, type PublicLibraryRecord } from '../../lib/api/discoverLibrary';
import { itemMediaUsageLabel, nameRoleLabel, PROVENANCE_ROLES, recordTypeLabel } from '../../lib/api/library';
import { ApiError } from '../../lib/apiClient';
import { borrowPath, lookForRecord } from '../../lib/otherLibraries';
import { CollectionSiteShell } from './components/CollectionSiteShell';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import RequestCopy from './libraryPatron/RequestCopy';
import { CatalogAccountLink } from './libraryPatron/CatalogAccountLink';
import HoldTitle from './libraryPatron/HoldTitle';
import { useLibraryPatronSession } from './libraryPatron/useLibraryPatronSession';
import { cannotRequest, PATRON_LINK_CLASS, patronPath, rememberReturn } from './libraryPatron/patronText';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;

function details(r: PublicLibraryRecord): [string, string | null][] {
  const where = [r.place, r.publisher].filter(Boolean).join(': ');
  return [
    ['Format', recordTypeLabel(r.record_type)],
    ['Edition', r.edition],
    ['Published', [where, r.date_display].filter(Boolean).join(', ') || null],
    ['Description', r.extent],
    ['Series', r.series_statement],
    ['Language', r.language],
    ['Format details', r.format_notes],
    ['Notes', r.notes],
    ['ISBN', r.isbn],
    ['ISSN', r.issn],
    ['LCCN', r.lccn],
    ['Call number', r.call_number],
  ];
}

const SCHEMA_TYPES: Record<string, string> = {
  book: 'Book', pamphlet: 'Book', braille: 'Book', large_print: 'Book',
  serial: 'Periodical', audio: 'AudioObject', video: 'VideoObject', manuscript: 'Manuscript',
};

/** schema.org data for search engines; "<" is escaped so no value can end the script. */
function jsonLd(r: PublicLibraryRecord, url: string): string {
  const data: Record<string, unknown> = {
    '@context': 'https://schema.org',
    '@type': SCHEMA_TYPES[r.record_type] ?? 'CreativeWork',
    name: r.subtitle ? `${r.title}: ${r.subtitle}` : r.title,
    url,
  };
  const authors = r.names.filter((n) => n.role === 'author').map((n) => ({ '@type': 'Person', name: n.heading }));
  // Former owners, binders and the like are the copy's history, not contributors.
  const others = r.names.filter((n) => n.role !== 'author' && !PROVENANCE_ROLES.has(n.role))
    .map((n) => ({ '@type': 'Person', name: n.heading }));
  const optional: Record<string, unknown> = {
    author: authors.length ? authors : null,
    contributor: others.length ? others : null,
    about: r.subjects.length ? r.subjects : null,
    datePublished: r.date_display,
    publisher: r.publisher ? { '@type': 'Organization', name: r.publisher } : null,
    isbn: r.isbn,
    issn: r.issn,
    inLanguage: r.language,
    bookEdition: r.edition,
    image: r.images[0]?.url ?? null,
  };
  for (const [k, v] of Object.entries(optional)) if (v) data[k] = v;
  return JSON.stringify(data).replace(/</g, '\\u003c');
}

function copyLabel(i: { enumeration: string | null; copy_number: string | null; chronology: string | null }) {
  return [i.enumeration, i.chronology, i.copy_number ? `copy ${i.copy_number}` : null].filter(Boolean).join(', ') || 'Copy';
}

/** Whether there's one to be had, and where, before anything else about it. */
function Availability({ copies }: { copies: PublicLibraryItem[] }) {
  if (copies.length === 0) return null;
  const inNow = copies.filter((i) => i.status === 'available');
  if (inNow.length === 0) {
    return (
      <p className="mt-3 flex items-center gap-2 text-ink">
        <Clock size={20} className="shrink-0 text-semantic-warning" aria-hidden="true" />
        <span className="font-medium">Not available now</span>
      </p>
    );
  }
  const where = [inNow[0].temporary_location ?? inNow[0].location, inNow[0].call_number].filter(Boolean).join(' · ');
  return (
    <p className="mt-3 flex items-start gap-2 text-ink">
      <CircleCheck size={20} className="mt-0.5 shrink-0 text-semantic-success" aria-hidden="true" />
      <span>
        <span className="font-medium text-semantic-success">
          {copies.length === 1 ? 'Available' : `${inNow.length} of ${copies.length} copies available`}
        </span>
        {where && <span className="block text-sm">{where}</span>}
      </span>
    </p>
  );
}

export default function LibraryRecordPublicPage() {
  const { orgSlug, recordId } = useParams<{ orgSlug: string; recordId: string }>();
  const uid = useId();

  useEffect(() => {
    const loader = document.getElementById('initial-loader');
    if (loader) {
      loader.classList.add('fade-out');
      setTimeout(() => loader.remove(), 300);
    }
  }, []);

  const { data: info } = useQuery({
    queryKey: ['discover-info', orgSlug],
    queryFn: () => getDiscoverInfo(orgSlug!),
    enabled: !!orgSlug,
  });
  const { data: record, isLoading, error } = useQuery({
    queryKey: ['public-library-record', orgSlug, recordId],
    queryFn: () => getPublicLibraryRecord(orgSlug!, recordId!),
    enabled: !!orgSlug && !!recordId,
    retry: false,
  });
  const queryClient = useQueryClient();
  const location = useLocation();
  const patronSession = useLibraryPatronSession(orgSlug);
  // Copies can be requested, and the title held, here when the library lets
  // patrons do so from its catalog and the patron isn't stopped from it.
  const requestsOffer = !!record?.requests_enabled && patronSession.features.requests;
  const holdsOffer = !!record?.holds_enabled && patronSession.features.holds;
  const offer = patronSession.enabled && (requestsOffer || holdsOffer);
  const doing = [holdsOffer && 'place holds', requestsOffer && 'request copies'].filter(Boolean).join(' or ');
  const stopped = patronSession.patron && offer ? cannotRequest(patronSession.patron, doing) : null;
  const ready = !!patronSession.patron && !stopped;
  // Copies that are volumes of a set (v.1, v.2) can each be held.
  const volumes = new Set((record?.holdings ?? []).flatMap((h) => h.items)
    .filter((i) => i.enumeration || i.chronology).map((i) => `${i.enumeration ?? ''}|${i.chronology ?? ''}`));
  const byVolume = volumes.size > 1;
  const holdOne = (item: PublicLibraryItem) => ready && holdsOffer && byVolume && !!(item.enumeration || item.chronology);
  const requestOne = requestsOffer && patronSession.enabled && !stopped;
  const copies = (record?.holdings ?? []).flatMap((h) => h.items);
  const allOut = copies.length > 0 && !copies.some((i) => i.status === 'available');
  const refreshRecord = () => queryClient.invalidateQueries({ queryKey: ['public-library-record', orgSlug, recordId] });
  const catalog = `/c/${orgSlug}/library`;
  const search = (key: string, value: string) => `${catalog}?${new URLSearchParams({ [key]: value }).toString()}`;
  const missing = error instanceof ApiError && error.status === 404;
  const cover = record?.images[0];

  return (
    <CollectionSiteShell info={info} orgSlug={orgSlug!}>
      <Helmet>
        <title>{[record?.title ?? 'Library record', info?.organization_name].filter(Boolean).join(' | ')}</title>
        {record && (
          <script type="application/ld+json">
            {jsonLd(record, `${window.location.origin}/c/${orgSlug}/library/${record.bib_record_id}`)}
          </script>
        )}
      </Helmet>
      <main id="main-content" tabIndex={-1} className="focus:outline-none">
      <div className="max-w-5xl mx-auto px-4 py-8">
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1 mb-4">
          <nav aria-label="Breadcrumb" className="text-sm">
            <ol className="flex flex-wrap gap-2 text-archive">
              <li><Link to={catalog} className={linkClass}>Library catalog</Link></li>
              {record && <li aria-current="page"><span aria-hidden="true">/ </span>{record.title}</li>}
            </ol>
          </nav>
          <CatalogAccountLink orgSlug={orgSlug!} />
        </div>

        {isLoading ? (
          <div className="flex justify-center py-16"><MadronaLoader label="Loading the record…" /></div>
        ) : missing || !record ? (
          <div className="py-16 text-center">
            <h1 className="text-xl font-medium text-ink">{missing ? 'This record is not in the catalog' : 'The record could not be loaded'}</h1>
            <p className="mt-2"><Link to={catalog} className={linkClass}>Search the catalog</Link></p>
          </div>
        ) : (
          <article aria-labelledby={`${uid}-title`} className={`grid gap-8 ${cover ? 'md:grid-cols-[minmax(0,1fr)_14rem]' : ''}`}>
            <div className="min-w-0 space-y-6">
              <header>
                <h1 id={`${uid}-title`} className="font-serif text-3xl text-ink">
                  {record.title}{record.subtitle ? `: ${record.subtitle}` : ''}
                </h1>
                {record.statement_of_responsibility && <p className="text-lg text-ink mt-1">{record.statement_of_responsibility}</p>}
                <Availability copies={copies} />
              </header>

              <section aria-labelledby={`${uid}-copies`}>
                <h2 id={`${uid}-copies`} className="text-lg font-semibold text-forest mb-2">Where to find it</h2>
                {offer && (
                  <div className="text-sm text-ink mb-3 space-y-2">
                    {!patronSession.patron && (
                      <p>
                        {holdsOffer && requestsOffer
                          ? 'Registered readers can place holds on this title, and request copies to use in the reading room.'
                          : holdsOffer ? 'Registered readers can place holds on this title.'
                            : 'Registered readers can request copies to use in the reading room.'}{' '}
                        <Link
                          to={patronPath(orgSlug!, 'sign-in')}
                          onClick={() => rememberReturn(orgSlug!, location.pathname)}
                          className={PATRON_LINK_CLASS}
                        >
                          Sign in
                        </Link>
                      </p>
                    )}
                    {stopped && <p className="text-semantic-error">{stopped}</p>}
                    {ready && requestsOffer && patronSession.note && (
                      <p className="text-archive whitespace-pre-line">{patronSession.note}</p>
                    )}
                    {ready && holdsOffer && (
                      <HoldTitle
                        orgSlug={orgSlug!}
                        recordId={record.bib_record_id}
                        hint={byVolume
                          ? 'This holds the next copy of any volume. To hold a particular volume, use Hold beside it below.'
                          : undefined}
                      />
                    )}
                  </div>
                )}
                {info?.borrow_pages && allOut && (
                  <p className="text-sm text-ink mb-3">
                    No copy is in now. Another library may have one:{' '}
                    <Link to={borrowPath(orgSlug!, lookForRecord(record))} className={linkClass}>search other libraries</Link>
                  </p>
                )}
                {record.holdings.length === 0 ? (
                  <p className="text-sm text-archive">No copies are listed. Ask the library.</p>
                ) : record.holdings.map((h, i) => {
                  // Copies shelved apart from their holding, or elsewhere for now, say where.
                  const where = (item: PublicLibraryItem) => [item.location ?? 'The library', item.call_number].filter(Boolean).join(' · ');
                  const showWhere = h.items.some((item) => item.temporary_location
                    || (item.location ?? null) !== (h.location ?? null)
                    || (item.call_number ?? null) !== (h.call_number ?? null));
                  return (
                    <div key={i} className="mb-4">
                      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
                      <div className="overflow-x-auto" role="region" aria-labelledby={`${uid}-h-${i}`} tabIndex={0}>
                        <table className="w-full text-sm border border-lichen rounded-lg">
                          <caption id={`${uid}-h-${i}`} className="text-left font-medium text-ink mb-1">
                            {[h.location ?? 'The library', h.call_number].filter(Boolean).join(' · ')}
                            {h.holdings_statement ? ` (${h.holdings_statement})` : ''}
                          </caption>
                          <thead className="bg-stone/50">
                            <tr>
                              <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Copy</th>
                              {showWhere && <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Where</th>}
                              <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Status</th>
                            </tr>
                          </thead>
                          <tbody>
                            {h.items.length === 0 ? (
                              <tr><td colSpan={2} className="px-3 py-2 text-archive">No copies listed</td></tr>
                            ) : h.items.map((item, j) => (
                              <tr key={j} className="border-t border-lichen">
                                <th scope="row" className="px-3 py-2 text-left font-normal text-ink">
                                  {copyLabel(item)}
                                  {item.material_type && ' '}
                                  {item.material_type && <span className="block text-archive">{item.material_type}</span>}
                                </th>
                                {showWhere && (
                                  <td className="px-3 py-2 text-ink">
                                    {where(item)}
                                    {item.temporary_location && ' '}
                                    {item.temporary_location && (
                                      <span className="block text-archive">Temporarily at {item.temporary_location}</span>
                                    )}
                                  </td>
                                )}
                                <td className="px-3 py-2 text-ink">
                                  <span className={item.status === 'available' ? 'font-medium text-semantic-success' : undefined}>
                                    {[item.status_label, ...(item.restrictions ?? [])].join(' · ')}
                                  </span>
                                  {item.item_id && (holdOne(item) || requestOne) && (
                                    <div className="flex flex-wrap items-start gap-2">
                                      {holdOne(item) && (
                                        <HoldTitle orgSlug={orgSlug!} recordId={record.bib_record_id} itemId={item.item_id} copy={copyLabel(item)} />
                                      )}
                                      {requestOne && (
                                        <RequestCopy
                                          orgSlug={orgSlug!}
                                          itemId={item.item_id}
                                          requestable={!!item.requestable}
                                          copy={copyLabel(item)}
                                          signedIn={!!patronSession.patron}
                                          closed={patronSession.closed}
                                          onRequested={() => void refreshRecord()}
                                        />
                                      )}
                                    </div>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {h.public_note && <p className="text-sm text-archive mt-1">{h.public_note}</p>}
                      {h.items.filter((item) => item.images.length > 0).map((item, j) => (
                        <figure key={`photos-${j}`} className="mt-3">
                          <figcaption className="text-sm font-medium text-ink mb-1">{`Photographs of ${copyLabel(item).toLowerCase() === 'copy' ? 'this copy' : copyLabel(item)}`}</figcaption>
                          <ul className="flex flex-wrap gap-3">
                            {item.images.map((img, k) => (
                              <li key={k} className="w-32">
                                <a href={img.url} className={`block ${focusRing}`}>
                                  <img
                                    src={img.thumbnail_url ?? img.url}
                                    alt={img.alt_text ?? `${itemMediaUsageLabel(img.usage_type) || 'Photograph'} of ${copyLabel(item)}`}
                                    className="w-full h-auto rounded border border-lichen"
                                  />
                                </a>
                                <p className="text-xs text-archive mt-1">{img.caption ?? itemMediaUsageLabel(img.usage_type)}</p>
                              </li>
                            ))}
                          </ul>
                        </figure>
                      ))}
                    </div>
                  );
                })}
              </section>

              <section aria-labelledby={`${uid}-details`}>
                <h2 id={`${uid}-details`} className="text-lg font-semibold text-forest mb-2">Details</h2>
                <dl className="grid grid-cols-1 sm:grid-cols-[10rem_1fr] gap-x-4 gap-y-2 text-sm">
                  {details(record).filter(([, v]) => v).map(([label, value]) => (
                    <div key={label} className="contents">
                      <dt className="font-medium text-ink">{label}</dt>
                      <dd className="text-ink whitespace-pre-line">{value}</dd>
                    </div>
                  ))}
                </dl>
              </section>

              {record.names.length > 0 && (
                <section aria-labelledby={`${uid}-names`}>
                  <h2 id={`${uid}-names`} className="text-lg font-semibold text-forest mb-2">Authors and contributors</h2>
                  <ul className="space-y-1 text-sm">
                    {record.names.map((n) => (
                      <li key={`${n.heading}-${n.role}`}>
                        <Link to={search('name', n.heading)} className={linkClass}>{n.heading}</Link>
                        <span className="text-archive">{` (${nameRoleLabel(n.role).toLowerCase()})`}</span>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              {record.subjects.length > 0 && (
                <section aria-labelledby={`${uid}-subjects`}>
                  <h2 id={`${uid}-subjects`} className="text-lg font-semibold text-forest mb-2">Subjects</h2>
                  <ul className="flex flex-wrap gap-2 text-sm">
                    {record.subjects.map((s) => (
                      <li key={s}><Link to={search('subject', s)} className={linkClass}>{s}</Link></li>
                    ))}
                  </ul>
                </section>
              )}

              {record.copy_notes.length > 0 && (
                <section aria-labelledby={`${uid}-copy-notes`}>
                  <h2 id={`${uid}-copy-notes`} className="text-lg font-semibold text-forest mb-2">About the library&apos;s copies</h2>
                  <dl className="space-y-3 text-sm">
                    {record.copy_notes.map((n, i) => (
                      <div key={i}>
                        <dt className="font-medium text-ink">{n.applies_to ? `${n.label} (${n.applies_to})` : n.label}</dt>
                        <dd className="text-ink whitespace-pre-line">{n.text}</dd>
                      </div>
                    ))}
                  </dl>
                </section>
              )}
            </div>

            {cover && (
              <aside aria-label="Images" className="space-y-4">
                {record.images.map((img, i) => (
                  <figure key={i}>
                    <img src={img.url} alt={img.alt_text ?? (i === 0 ? `Cover of ${record.title}` : '')} className="w-full max-w-[14rem] h-auto rounded border border-lichen" />
                    {img.caption && <figcaption className="text-xs text-archive mt-1">{img.caption}</figcaption>}
                  </figure>
                ))}
              </aside>
            )}
          </article>
        )}
      </div>
      </main>
    </CollectionSiteShell>
  );
}
