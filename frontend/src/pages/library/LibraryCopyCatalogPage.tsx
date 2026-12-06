import { useId, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQueries, useQuery } from '@tanstack/react-query';
import { BookCopy } from 'lucide-react';
import { ApiError, getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  addCopiedRecord,
  getCopyCatalogSources,
  recordTypeLabel,
  searchCopyCatalog,
  type CopyCatalogCandidate,
  type CopyCatalogIdentifier,
  type CopyCatalogSearchResult,
} from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;
const KIND_LABEL: Record<CopyCatalogIdentifier, string> = { isbn: 'ISBN', lccn: 'LCCN' };

interface Query {
  kind: CopyCatalogIdentifier;
  value: string;
}

function publication(c: CopyCatalogCandidate): string | null {
  const where = [c.place, c.publisher].filter(Boolean).join(': ');
  return [where, c.date_display].filter(Boolean).join(', ') || null;
}

/** One record a catalog returned: what it says, and a button to add it. */
function Candidate({ orgId, candidate }: { orgId: string; candidate: CopyCatalogCandidate }) {
  const id = useId();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // A duplicate the server found that the search did not (someone added it meanwhile).
  const [lateDuplicate, setLateDuplicate] = useState(false);
  const c = candidate;
  const duplicate = c.existing.length > 0 || lateDuplicate;
  const facts: [string, string | null][] = [
    ['Edition', c.edition],
    ['Published', publication(c)],
    ['Extent', c.extent],
    ['Type', recordTypeLabel(c.record_type)],
    ['Language', c.language],
    ['ISBN', c.isbn],
    ['LCCN', c.lccn],
    ['OCLC number', c.oclc_number],
    ['Call number', c.call_number],
    ['Names', c.names.map((n) => `${n.heading} (${n.role})`).join('; ') || null],
    ['Subjects', c.subjects.join('; ') || null],
  ];

  const add = async () => {
    setBusy(true);
    setError('');
    try {
      const added = await addCopiedRecord(orgId, c.marc, duplicate);
      navigate(`/organizations/${orgId}/library/${added.bib_record_id}`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setLateDuplicate(true);
      setError(getFriendlyErrorMessage(e));
      setBusy(false);
    }
  };

  return (
    <article aria-labelledby={`${id}-title`} className="border border-lichen rounded-lg p-4 space-y-3">
      <div>
        <h4 id={`${id}-title`} className="text-base font-semibold text-ink">
          {c.title}{c.subtitle ? `: ${c.subtitle}` : ''}
        </h4>
        {c.statement_of_responsibility && <p className="text-sm text-archive">{c.statement_of_responsibility}</p>}
      </div>
      <dl className="grid grid-cols-1 sm:grid-cols-[10rem_1fr] gap-x-4 gap-y-1 text-sm">
        {facts.filter(([, v]) => v).map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="font-medium text-ink">{label}</dt>
            <dd className="text-ink">{value}</dd>
          </div>
        ))}
      </dl>
      {c.notes.map((n) => <p key={n} className="text-sm text-archive">{n}</p>)}
      {c.existing.length > 0 && (
        <div id={`${id}-dup`} className="text-sm rounded p-3 text-semantic-warning bg-semantic-warning/10">
          <p className="font-medium">The library may already have this:</p>
          <ul className="list-disc ml-5">
            {c.existing.map((e) => (
              <li key={e.bib_record_id}>
                <Link to={`/organizations/${orgId}/library/${e.bib_record_id}`} className={linkClass}>{e.title}</Link>
                {' '}(same {e.matched_on})
              </li>
            ))}
          </ul>
        </div>
      )}
      <details className="text-sm">
        {/* Named for its record: each result has one. */}
        <summary aria-label={`MARC record: ${c.title}`} className={`cursor-pointer text-copper-dark rounded ${focusRing}`}>MARC record</summary>
        {/* Focusable so keyboard users can scroll a wide table (axe scrollable-region-focusable). */}
        {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
        <div className="overflow-x-auto mt-2" role="region" aria-labelledby={`${id}-marc`} tabIndex={0}>
          <table className="text-xs font-mono">
            <caption id={`${id}-marc`} className="sr-only">MARC fields of {c.title}</caption>
            <thead>
              <tr>
                <th scope="col" className="pr-3 text-left font-medium">Tag</th>
                <th scope="col" className="pr-3 text-left font-medium">Indicators</th>
                <th scope="col" className="text-left font-medium">Content</th>
              </tr>
            </thead>
            <tbody>
              {c.fields.map((f, i) => (
                <tr key={`${f.tag}-${i}`} className="align-top">
                  <th scope="row" className="pr-3 text-left font-normal">{f.tag}</th>
                  <td className="pr-3">{f.indicators ?? ''}</td>
                  <td className="whitespace-pre-wrap break-words">{f.text}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <button
        type="button"
        className={`${duplicate ? 'btn-secondary' : 'btn-primary'} text-sm min-h-[44px] ${focusRing}`}
        disabled={busy}
        aria-describedby={c.existing.length > 0 ? `${id}-dup` : undefined}
        aria-label={`${busy ? 'Adding…' : duplicate ? 'Add it anyway' : 'Add to the catalog'}: ${c.title}`}
        onClick={() => void add()}
      >
        {busy ? 'Adding…' : duplicate ? 'Add it anyway' : 'Add to the catalog'}
      </button>
    </article>
  );
}

function sourceStatus(label: string, kind: CopyCatalogIdentifier, state: {
  isPending: boolean; isError: boolean; data?: CopyCatalogSearchResult;
}): string {
  if (state.isPending) return `${label}: searching.`;
  if (state.isError) return `${label}: the search failed.`;
  const n = state.data?.candidates.length ?? 0;
  return n === 0 ? `${label}: no record with that ${KIND_LABEL[kind]}.` : `${label}: ${formatNumber(n)} ${n === 1 ? 'record' : 'records'}.`;
}

/** Copy cataloging: find a record by ISBN or LCCN in other catalogs and add it. */
export default function LibraryCopyCatalogPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const id = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const resultsRef = useRef<HTMLHeadingElement>(null);
  const [kind, setKind] = useState<CopyCatalogIdentifier>('isbn');
  const [value, setValue] = useState('');
  const [query, setQuery] = useState<Query | null>(null);
  const [formError, setFormError] = useState('');

  const sourcesQuery = useQuery({
    queryKey: ['library-copy-catalog-sources', orgId],
    queryFn: () => getCopyCatalogSources(orgId!),
    enabled: !!orgId,
  });
  const sources = sourcesQuery.data?.sources ?? [];
  // One request per catalog, so a fast one's records show without waiting for a slow one.
  const searches = useQueries({
    queries: sources.map((s) => ({
      queryKey: ['library-copy-catalog-search', orgId, s.key, query?.kind, query?.value],
      queryFn: () => searchCopyCatalog(orgId!, s.key, query!.kind, query!.value),
      enabled: !!orgId && !!query,
      retry: false,
      staleTime: 5 * 60 * 1000,
    })),
  });

  const submit = () => {
    const v = value.trim();
    if (!v) {
      setFormError(`Enter an ${KIND_LABEL[kind]}.`);
      inputRef.current?.focus();
      return;
    }
    setFormError('');
    setQuery({ kind, value: v });
    requestAnimationFrame(() => resultsRef.current?.focus());
  };

  const status = query
    ? sources.map((s, i) => sourceStatus(s.label, query.kind, searches[i] ?? { isPending: true, isError: false })).join(' ')
    : '';
  const off = sourcesQuery.isSuccess && sources.length === 0;

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-ink flex items-center gap-2">
          <BookCopy size={22} aria-hidden="true" className="text-bark" />
          Copy a record
        </h1>
        <p className="text-sm text-archive mt-1">
          Find a book by its ISBN or LCCN in {sources.length > 0 ? sources.map((s) => s.label).join(' and ') : 'other catalogs'},
          check the record, and add it to the catalog. The copy leaves out the other library&apos;s own holdings and local
          fields; add your holdings and items once it is in. Names and subjects are matched to the library&apos;s own
          headings, as on import.
        </p>
      </div>
      <div role="status" aria-live="polite" className="sr-only">{status}</div>

      {sourcesQuery.isError && (
        <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(sourcesQuery.error)}</p>
      )}
      {off ? (
        <p className="text-sm text-ink">
          Copy cataloging is turned off on this server: no catalogs to copy from are set up. An administrator can turn
          it on. You can still{' '}
          <Link to={`/organizations/${orgId}/library/create`} className={linkClass}>catalog a record by hand</Link>
          {' '}or{' '}
          <Link to={`/organizations/${orgId}/library/import`} className={linkClass}>import MARC records</Link>.
        </p>
      ) : (
        <form onSubmit={(e) => { e.preventDefault(); submit(); }} className="space-y-4" aria-label="Find a record">
          <fieldset>
            <legend className="text-sm font-medium text-ink mb-1">Find the book</legend>
            <div className="flex gap-4">
              {(['isbn', 'lccn'] as const).map((k) => (
                <div key={k} className="flex items-center gap-2">
                  <input
                    type="radio"
                    id={`${id}-kind-${k}`}
                    name={`${id}-kind`}
                    value={k}
                    checked={kind === k}
                    onChange={() => setKind(k)}
                    className="h-4 w-4"
                  />
                  <label htmlFor={`${id}-kind-${k}`} className="text-sm text-ink">By {KIND_LABEL[k]}</label>
                </div>
              ))}
            </div>
          </fieldset>
          <div>
            <label htmlFor={`${id}-value`} className="block text-sm font-medium text-ink mb-1">{KIND_LABEL[kind]}</label>
            <div className="flex flex-wrap gap-2">
              <input
                ref={inputRef}
                id={`${id}-value`}
                type="text"
                inputMode={kind === 'isbn' ? 'numeric' : 'text'}
                autoComplete="off"
                spellCheck={false}
                value={value}
                onChange={(e) => setValue(e.target.value)}
                aria-describedby={formError ? `${id}-err` : `${id}-hint`}
                aria-invalid={!!formError}
                className="input min-h-[44px] w-full sm:w-72"
              />
              <button type="submit" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} disabled={!orgId || sourcesQuery.isPending}>
                Search
              </button>
            </div>
            <p id={`${id}-hint`} className="text-xs text-archive mt-1">
              {kind === 'isbn'
                ? 'The 10 or 13 digits, with or without hyphens, as in 978-0-262-03384-8.'
                : 'As printed, as in 2009008593 or 85-2.'}
            </p>
            {formError && <p id={`${id}-err`} role="alert" className="text-sm text-semantic-error mt-1">{formError}</p>}
          </div>
        </form>
      )}

      {query && (
        <section aria-labelledby={`${id}-results`} className="space-y-6">
          <h2 ref={resultsRef} tabIndex={-1} id={`${id}-results`} className="text-lg font-semibold text-ink focus-visible:outline-none">
            Records for {KIND_LABEL[query.kind]} {query.value}
          </h2>
          {sources.map((s, i) => {
            const r = searches[i];
            const candidates = r?.data?.candidates ?? [];
            return (
              <section key={s.key} aria-labelledby={`${id}-src-${s.key}`} className="space-y-3">
                <h3 id={`${id}-src-${s.key}`} className="text-base font-semibold text-ink">{s.label}</h3>
                {(!r || r.isPending) && <p className="text-sm text-archive">Searching…</p>}
                {r?.isError && <p className="text-sm text-semantic-error">{getFriendlyErrorMessage(r.error)}</p>}
                {r?.isSuccess && candidates.length === 0 && (
                  <p className="text-sm text-archive">No record with that {KIND_LABEL[query.kind]}.</p>
                )}
                {candidates.length > 0 && orgId && (
                  <ul className="space-y-3">
                    {candidates.map((c, j) => (
                      <li key={`${s.key}-${j}`}><Candidate orgId={orgId} candidate={c} /></li>
                    ))}
                  </ul>
                )}
              </section>
            );
          })}
          <p className="text-sm">
            Not found?{' '}
            <Link to={`/organizations/${orgId}/library/create`} className={linkClass}>Catalog it by hand</Link>.
          </p>
        </section>
      )}
    </div>
  );
}
