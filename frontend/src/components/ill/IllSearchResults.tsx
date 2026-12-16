/**
 * IllSearchResults — what every library's catalog has of what is looked for.
 *
 * What is in the shared catalog is shown at once. Other libraries answer in
 * their own time, and what they have is shown as they do. It can be narrowed
 * by format, library, author, subject and year. ``children`` says what can be
 * done about a title.
 */
import { useId, useMemo, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { X } from 'lucide-react';
import { useIllSearch } from '../../hooks/useIllSearch';
import {
  lookAtIllTitle, type IllCatalogState, type IllHolding, type IllQuery, type IllResults, type IllTitle,
} from '../../lib/api/ill';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { FacetGroup } from '../library/FacetGroup';
import { Labelled, Tick } from './illUi';
import { button, fieldClass, focusRing, linkClass } from './illStyles';
import {
  authorOf, AVAILABILITY_LABELS, count, holdingsOf, ILL_SORTS, isLeft, isUnchecked, NO_FILTERS, sorted, withChecked,
  type IllFilters, type IllSort,
} from './illResults';

const PAGE = 25;
const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

/** Given a title, and the id of what names it. */
type Children = ((title: IllTitle, titleId: string) => ReactNode) | undefined;

function Holding({ holding: h, checking }: { holding: IllHolding; checking: boolean }) {
  const tone = h.status === 'available' ? 'text-semantic-success' : h.status === 'unknown' ? 'text-ink' : 'text-archive';
  return (
    <tr className="border-t border-lichen align-top">
      <th scope="row" className="py-2 pr-4 text-left font-normal text-ink">{h.library}</th>
      <td className="py-2 pr-4 text-ink">{[h.location, h.call_number].filter(Boolean).join(', ') || '—'}</td>
      <td className={`py-2 font-medium ${tone}`}>
        {checking && isUnchecked(h) ? <span className="font-normal text-archive">Checking…</span> : AVAILABILITY_LABELS[h.status]}
        {h.copies > 1 && h.status === 'available' && ` (${formatNumber(h.available)} of ${formatNumber(h.copies)})`}
        {h.status === 'out' && h.due && <span className="font-normal">, due {formatDayShort(h.due)}</span>}
        {h.as_of && h.status !== 'unknown' && h.status !== 'not_lent' && (
          <span className="block text-xs font-normal text-archive">As of {formatDayShort(h.as_of)}</span>
        )}
      </td>
    </tr>
  );
}

/** How long what a library's system said of a title is gone by. */
const FRESH = 2 * 60_000;

function Title({ title, filters, at, searching, children }: {
  title: IllTitle;
  filters: IllFilters;
  at: string;
  searching: boolean;
  children: Children;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  // Only the first titles found in the shared catalog are checked as they're
  // found; another is when it's looked at.
  const { data: now, isFetching } = useQuery({
    queryKey: ['ill-title', at, title.key],
    queryFn: () => lookAtIllTitle(at, title.key),
    enabled: open && !searching && title.holdings.some(isUnchecked),
    staleTime: FRESH,
    retry: false,
  });
  const t = useMemo(() => withChecked(title, now?.holdings), [title, now]);
  const holdings = holdingsOf(t, filters);
  const checking = searching || isFetching;
  const years = t.first_year && t.year && t.first_year !== t.year ? `${t.first_year}–${t.year}` : t.year;
  const available = holdings.filter((h) => h.status === 'available').length;
  return (
    <li className="bg-parchment border border-lichen rounded-lg px-6 py-4">
      <h3 id={`${id}-title`} className="text-base font-semibold text-ink">
        {t.title}{t.subtitle && <span className="font-normal">: {t.subtitle}</span>}
      </h3>
      {t.author && <p className="text-sm text-ink">{t.author}</p>}
      <p className="text-sm text-archive">{[t.format_label, years, t.publisher, t.edition].filter(Boolean).join(' · ')}</p>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
        <p className="text-sm">
          {available > 0
            ? <span className="font-medium text-semantic-success">In at {plural(available, 'library', 'libraries')}</span>
            : (
              <span className="text-ink">
                {checking && holdings.some(isUnchecked) ? 'Checking whether it’s in…'
                  : holdings.some((h) => h.status === 'unknown') ? 'May be in' : 'Not in anywhere now'}
              </span>
            )}
        </p>
        <button type="button" aria-expanded={open} aria-controls={`${id}-more`} onClick={() => setOpen(!open)}
          aria-describedby={`${id}-title`} className={`text-sm ${linkClass}`}>
          {open ? 'Hide' : 'Show'} {plural(holdings.length, 'library', 'libraries')}
        </button>
      </div>
      <div id={`${id}-more`} hidden={!open} className="mt-3">
        {open && (
          <>
            <p role="status" className="sr-only">{checking && holdings.some(isUnchecked) ? 'Checking which copies are in' : ''}</p>
            <table className="w-full text-sm" aria-labelledby={`${id}-title`}>
              <thead>
                <tr className="text-left text-archive">
                  <th scope="col" className="pb-1 pr-4 font-medium">Library</th>
                  <th scope="col" className="pb-1 pr-4 font-medium">Where</th>
                  <th scope="col" className="pb-1 font-medium">Is it in?</th>
                </tr>
              </thead>
              <tbody>{holdings.map((h) => <Holding key={`${h.connection_id} ${h.library_id}`} holding={h} checking={checking} />)}</tbody>
            </table>
            {t.summary && <p className="mt-3 text-sm text-ink">{t.summary}</p>}
            <dl className="mt-3 grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
              {t.subjects.length > 0 && (<><dt className="text-archive">Subjects</dt><dd className="text-ink">{t.subjects.join('; ')}</dd></>)}
              {t.isbns.length > 0 && (<><dt className="text-archive">ISBN</dt><dd className="text-ink">{t.isbns.slice(0, 6).join(', ')}</dd></>)}
              {t.oclc && (<><dt className="text-archive">OCLC number</dt><dd className="text-ink">{t.oclc}</dd></>)}
              {t.lccn && (<><dt className="text-archive">LCCN</dt><dd className="text-ink">{t.lccn}</dd></>)}
            </dl>
          </>
        )}
      </div>
      {children?.(t, `${id}-title`)}
    </li>
  );
}

function Failed({ catalogs, problem }: { catalogs: IllCatalogState[]; problem: string }) {
  if (!catalogs.length) return null;
  return (
    <div>
      <p className="font-medium">{plural(catalogs.length, 'catalog', 'catalogs')} {problem}</p>
      <ul className="list-disc pl-5">{catalogs.map((c) => <li key={c.connection_id}>{c.name}{c.message && `: ${c.message}`}</li>)}</ul>
    </div>
  );
}

function Catalogs({ results: { catalogs, more }, onAgain, searching }: { results: IllResults; onAgain: () => void; searching: boolean }) {
  const failed = catalogs.filter((c) => c.state === 'failed');
  const cut = !searching && (more || catalogs.some((c) => c.found > c.shown));
  if (!failed.length && !cut) return null;
  return (
    <div className="bg-parchment border border-lichen rounded-lg px-6 py-3 mb-4 text-sm text-ink space-y-2">
      <Failed catalogs={failed.filter((c) => !c.shared)} problem="couldn’t be searched" />
      <Failed catalogs={failed.filter((c) => c.shared)} problem="couldn’t say which copies are in" />
      {failed.length > 0 && !searching && <button type="button" onClick={onAgain} className={linkClass}>Search again</button>}
      {cut && <p>The libraries have more than is shown. Add a word or a field to find the rest.</p>}
    </div>
  );
}

function Filters({ titles, filters, onChange }: { titles: IllTitle[]; filters: IllFilters; onChange: (f: IllFilters) => void }) {
  const id = useId();
  // On a narrow screen they'd be ahead of what was found, so they're folded away.
  const [open, setOpen] = useState(false);
  const of = (key: keyof IllFilters) => titles.filter((t) => isLeft(t, filters, key));
  const toggle = (key: 'formats' | 'libraries' | 'authors' | 'subjects') => (value: string) => onChange({
    ...filters,
    [key]: filters[key].includes(value) ? filters[key].filter((v) => v !== value) : [...filters[key], value],
  });
  const without = { ...filters, libraries: [] };
  return (
    <section aria-labelledby={`${id}-h`} className="bg-parchment border border-lichen rounded-lg px-4 py-4">
      <div className="flex items-center justify-between gap-2">
        <h2 id={`${id}-h`} className="text-base font-semibold text-forest">Narrow it down</h2>
        <button type="button" aria-expanded={open} aria-controls={`${id}-filters`} aria-describedby={`${id}-h`}
          onClick={() => setOpen(!open)} className={`lg:hidden min-h-[44px] px-2 text-sm ${linkClass}`}>
          {open ? 'Hide' : 'Show'}
        </button>
      </div>
      <div id={`${id}-filters`} className={`mt-4 space-y-4 ${open ? '' : 'hidden lg:block'}`}>
        <Tick label="In now" hint="Where the library says" checked={filters.available} onChange={(available) => onChange({ ...filters, available })} />
        <Labelled label="Words in the title or author">
          {(ids) => <input {...ids} value={filters.words} onChange={(e) => onChange({ ...filters, words: e.target.value })} className={fieldClass} />}
        </Labelled>
        <FacetGroup id={`${id}-f`} label="Format" chosen={filters.formats} onToggle={toggle('formats')}
          buckets={count(of('formats'), (t) => [t.format_label], 20)} />
        <FacetGroup id={`${id}-l`} label="Library" chosen={filters.libraries} onToggle={toggle('libraries')}
          buckets={count(of('libraries'), (t) => holdingsOf(t, without).map((h) => h.library), 250)} />
        <FacetGroup id={`${id}-a`} label="Author" chosen={filters.authors} onToggle={toggle('authors')}
          buckets={count(of('authors'), (t) => [authorOf(t)])} />
        <FacetGroup id={`${id}-s`} label="Subject" chosen={filters.subjects} onToggle={toggle('subjects')}
          buckets={count(of('subjects'), (t) => t.subjects)} />
        <fieldset>
          <legend className="text-sm font-medium text-ink mb-1">Year</legend>
          <div className="grid grid-cols-2 gap-2">
            {(['from', 'to'] as const).map((k) => (
              <Labelled key={k} label={k === 'from' ? 'From' : 'To'}>
                {(ids) => (
                  <input {...ids} inputMode="numeric" maxLength={4} value={filters[k]} className={fieldClass}
                    onChange={(e) => onChange({ ...filters, [k]: e.target.value })} />
                )}
              </Labelled>
            ))}
          </div>
        </fieldset>
      </div>
    </section>
  );
}

export default function IllSearchResults({ at, query, nowhere, children }: {
  /** Where to search (useIllSearch). */
  at: string;
  query: IllQuery;
  /** What to say if there is no catalog to search. */
  nowhere?: ReactNode;
  children?: Children;
}) {
  const id = useId();
  const { results, error, searching, again } = useIllSearch(at, query);
  const [filters, setFilters] = useState(NO_FILTERS);
  const [sort, setSort] = useState<IllSort>('best');
  const [shown, setShown] = useState(PAGE);
  const titles = useMemo(() => results?.titles ?? [], [results]);
  const left = useMemo(
    () => sorted(titles.filter((t) => isLeft(t, filters)), sort),
    [titles, filters, sort],
  );
  const narrowed = JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);
  const catalogs = results?.catalogs ?? [];
  const answered = catalogs.length - (results?.searching ?? 0);
  const said = `${plural(left.length, 'title', 'titles')}${narrowed ? ` of ${formatNumber(titles.length)}` : ''}`;

  if (results && !catalogs.length) {
    return (
      <p className="bg-parchment border border-lichen rounded-lg px-6 py-4 text-sm text-ink">
        No library’s catalog can be searched yet. {nowhere}
      </p>
    );
  }
  return (
    <>
      <p role="status" className="sr-only">{searching ? 'Searching the libraries' : error ? '' : `Found ${said}`}</p>
      {error && (
        <div role="alert" className="bg-parchment border border-semantic-error/40 rounded-lg px-6 py-3 mb-4 text-sm text-semantic-error">
          {error} <button type="button" onClick={again} className={linkClass}>Search again</button>
        </div>
      )}
      {results && <Catalogs results={results} onAgain={again} searching={searching} />}
      <div className="grid gap-4 lg:grid-cols-[16rem_1fr] items-start">
        {titles.length > 0
          ? <Filters titles={titles} filters={filters} onChange={(f) => { setFilters(f); setShown(PAGE); }} />
          : <div className="hidden lg:block" />}
        <section aria-labelledby={`${id}-h`} aria-busy={searching} className="min-w-0">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
            <div>
              <h2 id={`${id}-h`} className="text-lg font-medium text-ink">{titles.length || !searching ? said : 'Searching…'}</h2>
              {searching && catalogs.length > 0 && (
                <div className="flex items-center gap-2 text-sm text-archive">
                  <progress value={answered} max={catalogs.length} aria-label="Catalogs that have answered" className="w-32" />
                  {formatNumber(answered)} of {plural(catalogs.length, 'catalog has', 'catalogs have')} answered
                </div>
              )}
            </div>
            <div className="flex items-center gap-2">
              {narrowed && (
                <button type="button" onClick={() => { setFilters(NO_FILTERS); setShown(PAGE); }}
                  className={`inline-flex items-center gap-1 text-sm px-2 min-h-[44px] rounded text-copper-dark hover:text-ink ${focusRing}`}>
                  <X size={14} aria-hidden="true" /> Show all
                </button>
              )}
              {titles.length > 1 && (
                <>
                  <label htmlFor={`${id}-sort`} className="text-sm text-ink">Order</label>
                  <select id={`${id}-sort`} value={sort} onChange={(e) => setSort(e.target.value as IllSort)} className={`${fieldClass} !w-auto`}>
                    {ILL_SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                  </select>
                </>
              )}
            </div>
          </div>
          {!searching && !error && !left.length && (
            <p className="text-sm text-ink">
              {narrowed ? 'None of the titles found fit. Show all to see them.' : 'No library that answered has it. Check the spelling, or try fewer words.'}
            </p>
          )}
          {left.length > 0 && (
            <ul className="space-y-3">
              {left.slice(0, shown).map((t) => (
                <Title key={t.key} title={t} filters={filters} at={at} searching={searching}>{children}</Title>
              ))}
            </ul>
          )}
          {left.length > shown && (
            <button type="button" onClick={() => setShown(shown + PAGE)} className={`mt-4 ${button.secondary}`}>
              Show more
            </button>
          )}
        </section>
      </div>
    </>
  );
}
