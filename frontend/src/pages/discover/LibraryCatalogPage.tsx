/**
 * LibraryCatalogPage — the Library public catalog's search.
 *
 * Route: /c/:orgSlug/library
 *
 * The search and its filters live in the URL, so a result list can be shared
 * or bookmarked. Records hidden from the public catalog never reach this
 * page; the API leaves them out (routers/discover_library.py).
 */
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Helmet } from 'react-helmet-async';
import { BookOpen, Check, ChevronDown, SlidersHorizontal } from 'lucide-react';
import { getDiscoverInfo } from '../../lib/api/discover';
import { searchPublicLibrary, type PublicLibraryQuery, type PublicLibraryRecordSummary } from '../../lib/api/discoverLibrary';
import { RECORD_TYPES, recordTypeLabel, type LibrarySort } from '../../lib/api/library';
import { ApiError } from '../../lib/apiClient';
import { borrowPath } from '../../lib/otherLibraries';
import { formatNumber } from '@/lib/formatters';
import { CollectionSiteShell } from './components/CollectionSiteShell';
import { CatalogAccountLink } from './libraryPatron/CatalogAccountLink';
import { FacetGroup } from '../../components/library/FacetGroup';
import { NoCover } from '../../components/library/NoCover';
import { MadronaLoader } from '../../components/ui/MadronaLoader';

const LIMIT = 20;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
type Facet = 'language' | 'subject' | 'name' | 'location';
const FACETS: { key: Facet; label: string }[] = [
  { key: 'subject', label: 'Subject' },
  { key: 'name', label: 'Author or contributor' },
  { key: 'language', label: 'Language' },
  { key: 'location', label: 'Location' },
];
const SORTS: { value: LibrarySort; label: string }[] = [
  { value: 'relevance', label: 'Best match' },
  { value: 'title', label: 'Title' },
  { value: 'year_desc', label: 'Newest first' },
  { value: 'year_asc', label: 'Oldest first' },
];

const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

function Availability({ record: r }: { record: PublicLibraryRecordSummary }) {
  if (r.copies === 0) return <p className="text-sm text-archive mt-1">No copies listed</p>;
  if (r.available === 0) {
    return <p className="text-sm text-archive mt-1">{r.copies === 1 ? 'Not available now' : `None of ${formatNumber(r.copies)} copies available now`}</p>;
  }
  return (
    <p className="text-sm font-medium text-semantic-success mt-1 flex items-center gap-1">
      <Check size={16} className="shrink-0" aria-hidden="true" />
      {r.copies === 1 ? 'Available' : `${formatNumber(r.available)} of ${formatNumber(r.copies)} copies available`}
    </p>
  );
}

function publication(r: PublicLibraryRecordSummary): string | null {
  const where = [r.place, r.publisher].filter(Boolean).join(': ');
  return [where, r.date_display].filter(Boolean).join(', ') || null;
}

export default function LibraryCatalogPage() {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const [params, setParams] = useSearchParams();
  const uid = useId();
  const resultsRef = useRef<HTMLHeadingElement>(null);
  const q = params.get('q') ?? '';
  const [draft, setDraft] = useState(q);
  // On a phone, where they'd push the results off the screen.
  const [filtersShown, setFiltersShown] = useState(false);
  // The box follows the URL (back, forward, a subject link) without an effect.
  const [draftFor, setDraftFor] = useState(q);
  if (draftFor !== q) {
    setDraftFor(q);
    setDraft(q);
  }

  // Hide the initial loading overlay, as the other portal pages do.
  useEffect(() => {
    const loader = document.getElementById('initial-loader');
    if (loader) {
      loader.classList.add('fade-out');
      setTimeout(() => loader.remove(), 300);
    }
  }, []);

  const page = Math.max(1, Number(params.get('page') ?? '1') || 1);
  const sort = (params.get('sort') as LibrarySort | null) ?? 'relevance';
  const chosen = Object.fromEntries(FACETS.map((f) => [f.key, params.getAll(f.key)])) as Record<Facet, string[]>;
  const query: PublicLibraryQuery = {
    q: q || undefined,
    record_type: params.getAll('type'),
    ...chosen,
    available: params.get('available') === '1' || undefined,
    sort,
    limit: LIMIT,
    offset: (page - 1) * LIMIT,
  };

  const { data: info } = useQuery({
    queryKey: ['discover-info', orgSlug],
    queryFn: () => getDiscoverInfo(orgSlug!),
    enabled: !!orgSlug,
  });
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ['public-library', orgSlug, params.toString()],
    queryFn: () => searchPublicLibrary(orgSlug!, query),
    enabled: !!orgSlug,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const missing = error instanceof ApiError && error.status === 404;

  const update = (change: (p: URLSearchParams) => void, { keepPage = false } = {}) => {
    const next = new URLSearchParams(params);
    change(next);
    if (!keepPage) next.delete('page');
    setParams(next);
  };
  const toggle = (key: string, value: string) =>
    update((p) => {
      const values = p.getAll(key);
      p.delete(key);
      for (const v of values.includes(value) ? values.filter((x) => x !== value) : [...values, value]) p.append(key, v);
    });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    update((p) => (draft.trim() ? p.set('q', draft.trim()) : p.delete('q')));
    requestAnimationFrame(() => resultsRef.current?.focus());
  };
  const goToPage = (n: number) => {
    update((p) => (n > 1 ? p.set('page', String(n)) : p.delete('page')), { keepPage: true });
    requestAnimationFrame(() => resultsRef.current?.focus());
  };

  const filters = ['type', ...FACETS.map((f) => f.key)].reduce((n, k) => n + params.getAll(k).length, 0)
    + (params.get('available') === '1' ? 1 : 0);
  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / LIMIT));
  const status = data && !isFetching
    ? `${plural(total, 'record', 'records')}${q ? ` for “${q}”` : ''}.${pages > 1 ? ` Page ${page} of ${pages}.` : ''}`
    : '';
  // Where they can be asked for what isn't here.
  const elsewhere = info?.borrow_pages ? borrowPath(orgSlug!, { q }) : null;
  const recordPath = (id: string) => `/c/${orgSlug}/library/${id}`;

  return (
    <CollectionSiteShell info={info} orgSlug={orgSlug!}>
      <Helmet>
        <title>{['Library catalog', info?.organization_name].filter(Boolean).join(' | ')}</title>
        <meta name="description" content={`Search the library of ${info?.organization_name || 'this organization'}.`} />
      </Helmet>
      <main id="main-content" tabIndex={-1} className="focus:outline-none">

      <section className="bg-forest">
        <div className="max-w-7xl mx-auto px-4 py-6 sm:py-12">
          <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
            <div>
              <h1 className="font-serif text-3xl sm:text-4xl font-light text-parchment flex items-center gap-3">
                <BookOpen size={32} aria-hidden="true" />
                Library catalog
              </h1>
              {info?.organization_name && <p className="text-parchment/70 mt-2">{info.organization_name}</p>}
            </div>
            <CatalogAccountLink orgSlug={orgSlug!} tone="band" />
          </div>
          <form role="search" onSubmit={submit} className="mt-4 sm:mt-6 flex gap-2 max-w-2xl">
            <label htmlFor={`${uid}-q`} className="sr-only">Search the library catalog</label>
            <input
              id={`${uid}-q`}
              type="search"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Title, author, subject, ISBN…"
              className={`flex-1 min-w-0 ${fieldClass}`}
            />
            <button type="submit" className={`btn btn-primary min-h-[44px] ${focusRing}`}>Search</button>
          </form>
        </div>
      </section>

      <p role="status" aria-live="polite" className="sr-only">{status}</p>

      {missing ? (
        <div className="max-w-7xl mx-auto px-4 py-16 text-center">
          <h2 className="text-xl font-medium text-ink">This catalog is not available</h2>
          <p className="text-archive mt-2">
            <Link to={`/c/${orgSlug}`} className={`text-copper-dark underline rounded ${focusRing}`}>Back to the collection</Link>
          </p>
        </div>
      ) : (
        <div className="max-w-7xl mx-auto px-4 py-4 lg:py-8 grid gap-4 lg:gap-8 lg:grid-cols-[16rem_minmax(0,1fr)] items-start">
          <section aria-labelledby={`${uid}-refine`}>
            <h2 id={`${uid}-refine`} className="sr-only lg:not-sr-only lg:mb-5 text-base font-semibold text-forest">Refine</h2>
            <button
              type="button"
              onClick={() => setFiltersShown((s) => !s)}
              aria-expanded={filtersShown}
              aria-controls={`${uid}-filters`}
              className={`btn btn-tertiary inline-flex items-center gap-2 min-h-[44px] lg:hidden ${focusRing}`}
            >
              <SlidersHorizontal size={18} aria-hidden="true" />
              {filters > 0 ? `Filters (${formatNumber(filters)})` : 'Filters'}
              <ChevronDown size={16} aria-hidden="true" className={filtersShown ? 'rotate-180' : ''} />
            </button>
            <div id={`${uid}-filters`} className={`space-y-5 ${filtersShown ? 'mt-4' : 'hidden'} lg:block lg:mt-0`}>
              <fieldset>
                <legend className="text-sm font-medium text-ink mb-1">Format</legend>
                <ul className="space-y-1">
                  {RECORD_TYPES.map((t) => (
                    <li key={t.value} className="flex items-start gap-2">
                      <input
                        type="checkbox"
                        id={`${uid}-type-${t.value}`}
                        checked={params.getAll('type').includes(t.value)}
                        onChange={() => toggle('type', t.value)}
                        className="h-4 w-4 mt-0.5"
                      />
                      <label htmlFor={`${uid}-type-${t.value}`} className="text-sm text-ink">{t.label}</label>
                    </li>
                  ))}
                </ul>
              </fieldset>
              {data?.facets && FACETS.map((f) => (
                <FacetGroup
                  key={f.key}
                  id={`${uid}-${f.key}`}
                  label={f.label}
                  buckets={data.facets?.[f.key] ?? []}
                  chosen={chosen[f.key]}
                  onToggle={(v) => toggle(f.key, v)}
                />
              ))}
              <div className="flex items-start gap-2">
                <input
                  type="checkbox"
                  id={`${uid}-available`}
                  checked={params.get('available') === '1'}
                  onChange={(e) => update((p) => (e.target.checked ? p.set('available', '1') : p.delete('available')))}
                  className="h-4 w-4 mt-0.5"
                />
                <label htmlFor={`${uid}-available`} className="text-sm text-ink">Available now</label>
              </div>
            </div>
          </section>

          <section aria-labelledby={`${uid}-results`} className="min-w-0">
            <div className="flex flex-wrap items-end justify-between gap-3 mb-4">
              <h2 ref={resultsRef} tabIndex={-1} id={`${uid}-results`} className="text-lg font-semibold text-ink focus:outline-none">
                {data ? plural(total, 'record', 'records') : 'Records'}
              </h2>
              <div>
                <label htmlFor={`${uid}-sort`} className="block text-xs text-archive">Sort by</label>
                <select
                  id={`${uid}-sort`}
                  value={sort}
                  onChange={(e) => update((p) => (e.target.value === 'relevance' ? p.delete('sort') : p.set('sort', e.target.value)))}
                  className={fieldClass}
                >
                  {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                </select>
              </div>
            </div>

            {isLoading && !data ? (
              <div className="flex justify-center py-16"><MadronaLoader label="Searching the catalog…" /></div>
            ) : error && !missing ? (
              <p role="alert" className="text-semantic-error">The catalog could not be searched. Try again in a moment.</p>
            ) : data && data.items.length === 0 ? (
              <div className="py-8 space-y-4">
                <p className="text-archive">No records match. Try fewer words or fewer filters.</p>
                {elsewhere && (
                  <>
                    <p className="text-ink">Another library may have it, and can lend it to you through yours.</p>
                    <Link to={elsewhere} className={`btn btn-primary min-h-[44px] inline-flex items-center ${focusRing}`}>
                      Search other libraries
                    </Link>
                  </>
                )}
              </div>
            ) : data ? (
              <ol className="space-y-4" start={(page - 1) * LIMIT + 1}>
                {data.items.map((r) => (
                  <li key={r.bib_record_id}>
                    <article aria-labelledby={`${uid}-r-${r.bib_record_id}`} className="flex gap-4 bg-parchment border border-lichen rounded-lg p-4">
                      <div className="w-16 shrink-0">
                        {r.cover_url
                          ? <img src={r.cover_url} alt="" className="w-16 h-auto rounded border border-lichen" loading="lazy" />
                          : <NoCover recordType={r.record_type} />}
                      </div>
                      <div className="min-w-0">
                        <h3 id={`${uid}-r-${r.bib_record_id}`} className="text-base font-semibold">
                          <Link to={recordPath(r.bib_record_id)} className={`text-copper-dark hover:text-ink rounded ${focusRing}`}>
                            {r.title}{r.subtitle ? `: ${r.subtitle}` : ''}
                          </Link>
                        </h3>
                        {r.statement_of_responsibility && <p className="text-sm text-ink">{r.statement_of_responsibility}</p>}
                        <p className="text-sm text-archive">
                          {[recordTypeLabel(r.record_type), r.edition, publication(r)].filter(Boolean).join(' · ')}
                        </p>
                        <Availability record={r} />
                      </div>
                    </article>
                  </li>
                ))}
              </ol>
            ) : null}

            {data && pages > 1 && (
              <nav aria-label="Result pages" className="mt-6 flex items-center justify-between">
                <p className="text-sm text-archive">Page {page} of {pages}</p>
                <div className="flex gap-2">
                  <button type="button" onClick={() => goToPage(page - 1)} disabled={page <= 1} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
                    Previous page
                  </button>
                  <button type="button" onClick={() => goToPage(page + 1)} disabled={page >= pages} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
                    Next page
                  </button>
                </div>
              </nav>
            )}
            {elsewhere && q && total > 0 && (
              <p className="mt-6 text-sm text-ink">
                Not what you’re looking for?{' '}
                <Link to={elsewhere} className={`text-copper-dark hover:text-ink underline rounded ${focusRing}`}>
                  Search other libraries for “{q}”
                </Link>
              </p>
            )}
          </section>
        </div>
      )}
      </main>
    </CollectionSiteShell>
  );
}
