/**
 * IllSearchPage — search every library's catalog at once, for interlibrary
 * loan.
 *
 * Route: /organizations/:orgId/bridge/ill/search   (?q, title, author, subject, isbn; request)
 *
 * What is looked for is in the address, so a search can be gone back to or
 * passed on. Libraries answer in their own time, and what they have is shown
 * as they do, narrowed here by format, library, author, subject and year.
 * What is found can be requested; or, looking for who else has something
 * already requested (``request``), its libraries asked for that.
 * Backend: routers/ill_search.py, services/ill_search.py.
 */
import { useId, useMemo, useRef, useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Search, X } from 'lucide-react';
import { useIllSearch } from '../../../hooks/useIllSearch';
import { usePermissions } from '../../../hooks/usePermissions';
import { illQueryIsEmpty, type IllCatalogState, type IllHolding, type IllQuery, type IllTitle } from '../../../lib/api/ill';
import { doToIllRequest, getIllRequest, illRequestKeys, type IllRequest } from '../../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { firstField, useFocusWhenLost } from '../../../lib/focusWhenLost';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { FacetGroup } from '../../../components/library/FacetGroup';
import IllRequestForm from '../../../components/bridge/IllRequestForm';
import { Labelled, PageHeader, Tick } from '../../../components/bridge/illUi';
import { button, fieldClass, focusRing, linkClass } from '../../../components/bridge/illStyles';
import {
  authorOf, AVAILABILITY_LABELS, count, holdingsOf, ILL_SORTS, isLeft, NO_FILTERS, sorted,
  type IllFilters, type IllSort,
} from '../../../components/bridge/illResults';

const PAGE = 25;
const FIELDS = ['q', 'title', 'author', 'subject', 'isbn'] as const;
const plural = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

function SearchForm({ query, onSearch }: { query: IllQuery; onSearch: (q: IllQuery) => void }) {
  const id = useId();
  const [draft, setDraft] = useState(query);
  // Going back to an earlier search puts it in the form.
  const [from, setFrom] = useState(query);
  if (JSON.stringify(from) !== JSON.stringify(query)) {
    setFrom(query);
    setDraft(query);
  }
  const [more, setMore] = useState(!!(query.title || query.author || query.subject || query.isbn));
  const [error, setError] = useState('');
  const input = (key: keyof IllQuery) => ({
    value: draft[key],
    maxLength: key === 'isbn' ? 40 : 300,
    onChange: (e: { target: { value: string } }) => setDraft({ ...draft, [key]: e.target.value }),
    className: fieldClass,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (illQueryIsEmpty(draft)) {
      setError('Type something to look for.');
      return;
    }
    setError('');
    onSearch(draft);
  };
  return (
    <form role="search" aria-label="Libraries" onSubmit={submit} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
      <label htmlFor={`${id}-q`} className="block text-sm font-medium text-ink mb-1">Title, author, subject or ISBN</label>
      <div className="flex flex-wrap gap-2">
        <input id={`${id}-q`} type="search" {...input('q')} className={`${fieldClass} flex-1 min-w-[14rem]`}
          aria-describedby={error ? `${id}-error` : undefined} aria-invalid={error ? true : undefined} />
        <button type="submit" className={button.primary}>Search</button>
      </div>
      {error && <p id={`${id}-error`} role="alert" className="text-sm text-semantic-error mt-1">{error}</p>}
      <button type="button" aria-expanded={more} aria-controls={`${id}-more`} onClick={() => setMore(!more)}
        className={`mt-2 text-sm ${linkClass}`}>
        {more ? 'Fewer fields' : 'More fields'}
      </button>
      <div id={`${id}-more`} hidden={!more} className="mt-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <Labelled label="Title">{(ids) => <input {...ids} {...input('title')} />}</Labelled>
          <Labelled label="Author">{(ids) => <input {...ids} {...input('author')} />}</Labelled>
          <Labelled label="Subject">{(ids) => <input {...ids} {...input('subject')} />}</Labelled>
          <Labelled label="ISBN">{(ids) => <input {...ids} {...input('isbn')} />}</Labelled>
        </div>
      </div>
    </form>
  );
}

function Holding({ holding: h }: { holding: IllHolding }) {
  const tone = h.status === 'available' ? 'text-semantic-success' : h.status === 'unknown' ? 'text-ink' : 'text-archive';
  return (
    <tr className="border-t border-lichen align-top">
      <th scope="row" className="py-2 pr-4 text-left font-normal text-ink">{h.library}</th>
      <td className="py-2 pr-4 text-ink">{[h.location, h.call_number].filter(Boolean).join(', ') || '—'}</td>
      <td className={`py-2 font-medium ${tone}`}>
        {AVAILABILITY_LABELS[h.status]}
        {h.copies > 1 && h.status === 'available' && ` (${formatNumber(h.available)} of ${formatNumber(h.copies)})`}
        {h.status === 'out' && h.due && <span className="font-normal">, due {formatDayShort(h.due)}</span>}
      </td>
    </tr>
  );
}

/** Request a title: or have these libraries asked for ``request``. */
function Request({ orgId, title: t, titleId, request }: { orgId: string; title: IllTitle; titleId: string; request: IllRequest | null }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [placed, setPlaced] = useState<IllRequest | null>(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState('');
  const areaRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  useFocusWhenLost(`${open} ${placed?.request_id}`, () => (open
    ? firstField(areaRef.current)
    : placed ? areaRef.current?.querySelector<HTMLElement>('a') : buttonRef.current));
  const at = (r: IllRequest) => `/organizations/${orgId}/bridge/ill/requests/${r.request_id}`;

  const ask = async () => {
    if (asking || !request) return;
    setAsking(true);
    setError('');
    try {
      const done = await doToIllRequest(orgId, request, 'lenders', {
        lenders: t.holdings.map((h) => ({ library_id: h.library_id, status: h.status, call_number: h.call_number, location: h.location })),
      });
      queryClient.setQueryData(illRequestKeys.one(orgId, done.request_id), done);
      void queryClient.invalidateQueries({ queryKey: [...illRequestKeys.all(orgId), 'list'] });
      navigate(at(done));
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
      setAsking(false);
    }
  };
  return (
    <div ref={areaRef} className="mt-3">
      <p role="status" className="text-sm text-ink">
        {placed && (
          <>Requested. <Link to={at(placed)} className={linkClass}>See request {placed.number}</Link></>
        )}
      </p>
      {error && <p role="alert" className="text-sm text-semantic-error mb-2">{error}</p>}
      {open ? (
        <div className="border border-lichen rounded-lg p-4">
          <IllRequestForm orgId={orgId} title={t} onCancel={() => setOpen(false)}
            onPlaced={(made) => {
              queryClient.setQueryData(illRequestKeys.one(orgId, made.request_id), made);
              void queryClient.invalidateQueries({ queryKey: illRequestKeys.all(orgId) });
              setPlaced(made);
              setOpen(false);
            }} />
        </div>
      ) : !placed && (
        <button ref={buttonRef} type="button" aria-describedby={titleId} aria-disabled={asking || undefined}
          className={button.secondary} onClick={() => (request ? void ask() : setOpen(true))}>
          {request ? (asking ? 'Asking…' : 'Ask these libraries') : 'Request'}
        </button>
      )}
    </div>
  );
}

function Title({ orgId, title: t, holdings, request, canRequest }: {
  orgId: string;
  title: IllTitle;
  holdings: IllHolding[];
  request: IllRequest | null;
  canRequest: boolean;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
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
            : <span className="text-ink">{holdings.some((h) => h.status === 'unknown') ? 'May be in' : 'Not in anywhere now'}</span>}
        </p>
        <button type="button" aria-expanded={open} aria-controls={`${id}-more`} onClick={() => setOpen(!open)}
          aria-describedby={`${id}-title`} className={`text-sm ${linkClass}`}>
          {open ? 'Hide' : 'Show'} {plural(holdings.length, 'library', 'libraries')}
        </button>
      </div>
      <div id={`${id}-more`} hidden={!open} className="mt-3">
        {open && (
          <>
            <table className="w-full text-sm" aria-labelledby={`${id}-title`}>
              <thead>
                <tr className="text-left text-archive">
                  <th scope="col" className="pb-1 pr-4 font-medium">Library</th>
                  <th scope="col" className="pb-1 pr-4 font-medium">Where</th>
                  <th scope="col" className="pb-1 font-medium">Is it in?</th>
                </tr>
              </thead>
              <tbody>{holdings.map((h) => <Holding key={`${h.connection_id} ${h.library_id}`} holding={h} />)}</tbody>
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
      {canRequest && <Request orgId={orgId} title={t} titleId={`${id}-title`} request={request} />}
    </li>
  );
}

function Catalogs({ catalogs, onAgain, searching }: { catalogs: IllCatalogState[]; onAgain: () => void; searching: boolean }) {
  const failed = catalogs.filter((c) => c.state === 'failed');
  const cut = catalogs.filter((c) => c.found > c.shown);
  if (!failed.length && (!cut.length || searching)) return null;
  return (
    <div className="bg-parchment border border-lichen rounded-lg px-6 py-3 mb-4 text-sm text-ink space-y-2">
      {failed.length > 0 && (
        <div>
          <p className="font-medium">{plural(failed.length, 'catalog', 'catalogs')} couldn’t be searched</p>
          <ul className="list-disc pl-5">{failed.map((c) => <li key={c.connection_id}>{c.name}: {c.message}</li>)}</ul>
          {!searching && <button type="button" onClick={onAgain} className={`mt-1 ${linkClass}`}>Search again</button>}
        </div>
      )}
      {cut.length > 0 && !searching && (
        <p>Some libraries have more than is shown. Add a word or a field to find the rest.</p>
      )}
    </div>
  );
}

function Filters({ titles, filters, onChange }: { titles: IllTitle[]; filters: IllFilters; onChange: (f: IllFilters) => void }) {
  const id = useId();
  const of = (key: keyof IllFilters) => titles.filter((t) => isLeft(t, filters, key));
  const toggle = (key: 'formats' | 'libraries' | 'authors' | 'subjects') => (value: string) => onChange({
    ...filters,
    [key]: filters[key].includes(value) ? filters[key].filter((v) => v !== value) : [...filters[key], value],
  });
  const without = { ...filters, libraries: [] };
  return (
    <section aria-labelledby={`${id}-h`} className="bg-parchment border border-lichen rounded-lg px-4 py-4 space-y-4">
      <h2 id={`${id}-h`} className="text-base font-semibold text-forest">Narrow it down</h2>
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
    </section>
  );
}

function Results({ orgId, query, request }: { orgId: string; query: IllQuery; request: IllRequest | null }) {
  const id = useId();
  const { hasPermission } = usePermissions();
  const { results, error, searching, again } = useIllSearch(orgId, query);
  const [filters, setFilters] = useState(NO_FILTERS);
  const [sort, setSort] = useState<IllSort>('best');
  const [shown, setShown] = useState(PAGE);
  const titles = useMemo(() => results?.titles ?? [], [results]);
  const left = useMemo(
    () => sorted(titles.filter((t) => isLeft(t, filters)), sort).map((t) => ({ t, holdings: holdingsOf(t, filters) })),
    [titles, filters, sort],
  );
  const narrowed = JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);
  const catalogs = results?.catalogs ?? [];
  const answered = catalogs.length - (results?.searching ?? 0);
  const said = `${plural(left.length, 'title', 'titles')}${narrowed ? ` of ${formatNumber(titles.length)}` : ''}`;

  if (results && !catalogs.length) {
    return (
      <p className="bg-parchment border border-lichen rounded-lg px-6 py-4 text-sm text-ink">
        No library’s catalog can be searched yet.
        {hasPermission('ill.manage') && (
          <> Connect one, and choose it for its library in{' '}
            <Link to={`/organizations/${orgId}/bridge/ill/libraries`} className={linkClass}>the directory</Link>.</>
        )}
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
      <Catalogs catalogs={catalogs} onAgain={again} searching={searching} />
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
              {left.slice(0, shown).map(({ t, holdings }) => (
                <Title key={t.key} orgId={orgId} title={t} holdings={holdings} request={request} canRequest={hasPermission('ill.request')} />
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

export default function IllSearchPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const [params, setParams] = useSearchParams();
  const query = Object.fromEntries(FIELDS.map((f) => [f, params.get(f) ?? ''])) as unknown as IllQuery;
  const key = JSON.stringify(query);
  const requestId = params.get('request') ?? '';
  const { data } = useQuery({
    queryKey: illRequestKeys.one(orgId, requestId),
    queryFn: () => getIllRequest(orgId, requestId),
    enabled: !!requestId,
  });
  // One that can't be added to now is left alone.
  const request = requestId && data?.may.includes('lenders') ? data : null;
  const search = (q: IllQuery) => setParams({
    ...Object.fromEntries(Object.entries(q).map(([k, v]) => [k, v.trim()]).filter(([, v]) => v)),
    ...(requestId && { request: requestId }),
  });
  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader icon={Search} title="Search libraries" intro="Every library’s catalog at once, with who has it in now." />
      {request && (
        <p className="bg-parchment border border-lichen rounded-lg px-6 py-3 mb-4 text-sm text-ink">
          Looking for libraries to ask for{' '}
          <Link to={`/organizations/${orgId}/bridge/ill/requests/${request.request_id}`} className={linkClass}>
            request {request.number}, {request.title}
          </Link>.{' '}
          <Link to={`?${new URLSearchParams(Object.entries(query).filter(([, v]) => v))}`} className={linkClass}>Just search</Link>
        </p>
      )}
      <SearchForm query={query} onSearch={search} />
      {!illQueryIsEmpty(query) && <Results key={key} orgId={orgId} query={query} request={request} />}
    </div>
  );
}
