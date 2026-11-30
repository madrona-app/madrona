import { useEffect, useId, useRef, useState } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { BookCopy, Download, FileUp, Library, Plus, X } from 'lucide-react';
import {
  exportMarc,
  getBibRecords,
  rebuildLibrarySearchIndex,
  RECORD_TYPES,
  recordTypeLabel,
  type BibRecord,
  type LibraryFacetBucket,
  type LibraryRecordFilters,
  type LibrarySort,
  type MarcFormat,
} from '../../lib/api/library';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';

const LIMIT = 25;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

function plural(n: number, one: string, many: string) {
  return `${formatNumber(n)} ${n === 1 ? one : many}`;
}

type ListFacet = 'language' | 'subject' | 'name' | 'location';
const FACET_LABELS: Record<ListFacet, string> = {
  language: 'Language', subject: 'Subject', name: 'Name', location: 'Shelving location',
};
const FACETS = Object.keys(FACET_LABELS) as ListFacet[];
const NO_FILTERS: Record<ListFacet, string[]> = { language: [], subject: [], name: [], location: [] };
const SORTS: { value: LibrarySort; label: string }[] = [
  { value: 'relevance', label: 'Best match' },
  { value: 'title', label: 'Title' },
  { value: 'year_desc', label: 'Newest first' },
  { value: 'year_asc', label: 'Oldest first' },
  { value: 'added', label: 'Recently added' },
];
const YEAR = /^-?\d{1,4}$/;

/** Values with their counts; a chosen value no longer among the counts still shows, so it can be cleared. */
function FacetGroup({ id, label, buckets, chosen, onToggle }: {
  id: string;
  label: string;
  buckets: LibraryFacetBucket[];
  chosen: string[];
  onToggle: (value: string) => void;
}) {
  const shown: { value: string; count: number | null }[] = buckets.map((b) => ({ value: b.value, count: b.count }));
  for (const v of chosen) if (!shown.some((b) => b.value === v)) shown.push({ value: v, count: null });
  if (shown.length === 0) return null;
  return (
    <fieldset>
      <legend className="text-sm font-medium text-ink mb-1">{label}</legend>
      <ul className="space-y-1">
        {shown.map((b, i) => (
          <li key={b.value} className="flex items-start gap-2">
            <input
              type="checkbox"
              id={`${id}-${i}`}
              checked={chosen.includes(b.value)}
              onChange={() => onToggle(b.value)}
              className="h-4 w-4 mt-0.5"
            />
            {/* One text node, so the accessible name is exactly what is shown. */}
            <label htmlFor={`${id}-${i}`} className="text-sm text-ink">
              {b.count != null ? `${b.value} (${formatNumber(b.count)})` : b.value}
            </label>
          </li>
        ))}
      </ul>
    </fieldset>
  );
}

function imprint(r: BibRecord): string | null {
  const parts = [r.place, r.publisher, r.date_display].filter(Boolean);
  return parts.length ? parts.join(', ') : null;
}

export default function LibraryRecordsPage() {
  const { orgId } = useParams<{ orgId: string }>();
  const location = useLocation();
  const { hasPermission } = usePermissions();
  const uid = useId();
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [recordType, setRecordType] = useState('');
  const [sort, setSort] = useState<LibrarySort>('relevance');
  const [chosen, setChosen] = useState<Record<ListFacet, string[]>>(NO_FILTERS);
  const [yearFrom, setYearFrom] = useState('');
  const [yearTo, setYearTo] = useState('');
  const [years, setYears] = useState<{ from?: number; to?: number }>({});
  const [available, setAvailable] = useState(false);
  const [reindexing, setReindexing] = useState(false);
  const [reindexMessage, setReindexMessage] = useState('');
  const [offset, setOffset] = useState(0);
  const tableRef = useRef<HTMLTableElement>(null);
  const pageChanged = useRef(false);
  const arrivalAnnouncement = (location.state as { announce?: string } | null)?.announce ?? '';
  const [exportFormat, setExportFormat] = useState<MarcFormat>('marcxml');
  const [exporting, setExporting] = useState(false);
  const [exported, setExported] = useState<{ url: string; filename: string } | null>(null);
  const [exportMessage, setExportMessage] = useState('');
  const [exportError, setExportError] = useState('');

  // Release the last export's object URL when it is replaced or the page closes.
  useEffect(() => () => { if (exported) URL.revokeObjectURL(exported.url); }, [exported]);

  useEffect(() => {
    const t = setTimeout(() => { setDebounced(search.trim()); setOffset(0); }, 300);
    return () => clearTimeout(t);
  }, [search]);

  // Years apply once they are whole years, after a pause in typing.
  useEffect(() => {
    const t = setTimeout(() => {
      const from = YEAR.test(yearFrom.trim()) ? Number(yearFrom) : undefined;
      const to = YEAR.test(yearTo.trim()) ? Number(yearTo) : undefined;
      setYears((y) => (y.from === from && y.to === to ? y : { from, to }));
      setOffset(0);
    }, 400);
    return () => clearTimeout(t);
  }, [yearFrom, yearTo]);

  const filters: LibraryRecordFilters = {
    q: debounced || undefined,
    record_type: recordType || undefined,
    ...Object.fromEntries(FACETS.filter((f) => chosen[f].length).map((f) => [f, chosen[f]])),
    year_from: years.from,
    year_to: years.to,
    available: available || undefined,
  };

  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ['library-records', orgId, filters, sort, offset],
    queryFn: () => getBibRecords(orgId!, { ...filters, sort, limit: LIMIT, offset }),
    enabled: !!orgId,
    placeholderData: keepPreviousData,
  });

  const records = data?.items ?? [];
  const total = data?.total ?? 0;
  const facets = data?.facets ?? null;
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + LIMIT, total);
  const facetCount = FACETS.reduce((n, f) => n + chosen[f].length, 0)
    + (years.from != null ? 1 : 0) + (years.to != null ? 1 : 0) + (available ? 1 : 0);
  const filtered = !!debounced || !!recordType || facetCount > 0;
  const typeLabel = recordType ? recordTypeLabel(recordType).toLowerCase() : '';

  const toggle = (facet: ListFacet, value: string) => {
    setChosen((c) => ({
      ...c,
      [facet]: c[facet].includes(value) ? c[facet].filter((v) => v !== value) : [...c[facet], value],
    }));
    setOffset(0);
  };
  const clearFilters = () => {
    setChosen(NO_FILTERS);
    setYearFrom('');
    setYearTo('');
    setAvailable(false);
    setOffset(0);
  };
  const chips: { key: string; label: string; remove: () => void }[] = [
    ...FACETS.flatMap((f) => chosen[f].map((v) => ({
      key: `${f}:${v}`, label: `${FACET_LABELS[f]}: ${v}`, remove: () => toggle(f, v),
    }))),
    ...(years.from != null ? [{ key: 'from', label: `From ${years.from}`, remove: () => setYearFrom('') }] : []),
    ...(years.to != null ? [{ key: 'to', label: `To ${years.to}`, remove: () => setYearTo('') }] : []),
    ...(available ? [{ key: 'available', label: 'A copy available', remove: () => setAvailable(false) }] : []),
  ];

  const doReindex = async () => {
    if (!orgId) return;
    setReindexing(true);
    setReindexMessage('Rebuilding the search index');
    try {
      const r = await rebuildLibrarySearchIndex(orgId);
      setReindexMessage(`Search index rebuilt: ${plural(r.indexed, 'record', 'records')}.`);
    } catch (e) {
      setReindexMessage(getFriendlyErrorMessage(e));
    } finally {
      setReindexing(false);
    }
  };

  // Move focus to the table after a page change, once the new rows are in.
  useEffect(() => {
    if (pageChanged.current && data && !isFetching) {
      pageChanged.current = false;
      tableRef.current?.focus();
    }
  }, [data, isFetching]);

  const doExport = async () => {
    if (!orgId) return;
    setExporting(true);
    setExportError('');
    setExportMessage('Preparing the export');
    try {
      const file = await exportMarc(orgId, { format: exportFormat, ...filters });
      const url = URL.createObjectURL(file.blob);
      setExported({ url, filename: file.filename });
      const a = document.createElement('a');
      a.href = url;
      a.download = file.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setExportMessage(`Exported ${filtered ? 'the matching records' : 'every record'} as ${file.filename}.`);
    } catch (e) {
      const m = getFriendlyErrorMessage(e);
      setExportError(m);
      setExportMessage(m);
    } finally {
      setExporting(false);
    }
  };

  const goTo = (next: number) => {
    pageChanged.current = true;
    setOffset(next);
  };

  let status = '';
  if (data && !isFetching) {
    const found = filtered
      ? `${plural(total, 'record matches', 'records match')}${debounced ? ` “${debounced}”` : ''}${typeLabel ? ` in ${typeLabel}` : ''}${facetCount ? `, with ${plural(facetCount, 'filter', 'filters')}` : ''}.`
      : `${plural(total, 'record', 'records')}.`;
    status = total > LIMIT ? `${found} Showing ${first} to ${last}.` : found;
  }

  return (
    <div className="max-w-6xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-3">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true">
              <Library size={28} className="text-bark" />
            </div>
            <div>
              <h1 className="text-2xl font-semibold text-ink">Library</h1>
              <p className="text-sm text-archive mt-0.5">
                {data ? plural(total, 'record', 'records') : 'Loading…'}
              </p>
            </div>
          </div>
          {hasPermission('library.create') && (
            <div className="flex flex-wrap gap-2">
              <Link
                to={`/organizations/${orgId}/library/copy`}
                className={`btn btn-tertiary flex items-center gap-2 no-underline min-h-[44px] ${focusRing}`}
              >
                <BookCopy size={18} aria-hidden="true" />
                Copy a record
              </Link>
              <Link
                to={`/organizations/${orgId}/library/import`}
                className={`btn btn-tertiary flex items-center gap-2 no-underline min-h-[44px] ${focusRing}`}
              >
                <FileUp size={18} aria-hidden="true" />
                Import MARC
              </Link>
              <Link
                to={`/organizations/${orgId}/library/create`}
                className={`btn btn-secondary flex items-center gap-2 no-underline min-h-[44px] ${focusRing}`}
              >
                <Plus size={18} aria-hidden="true" />
                New library record
              </Link>
            </div>
          )}
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Bibliographic records for books, serials, braille, large print and audio, with the
          holdings and items (copies, volumes, barcodes) the library has of each.
        </p>
      </div>

      <p role="status" aria-live="polite" className="sr-only">{arrivalAnnouncement || status}</p>
      <p aria-live="polite" className="sr-only">{exportMessage}</p>

      <div role="search" aria-label="Library records" className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6 grid gap-4 sm:grid-cols-[2fr_1fr_1fr]">
        <div>
          <label htmlFor={`${uid}-search`} className="block text-sm font-medium text-ink mb-1">
            Search library records
          </label>
          <input
            id={`${uid}-search`}
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-describedby={`${uid}-search-hint`}
            className={fieldClass}
          />
          <p id={`${uid}-search-hint`} className="text-xs text-archive mt-1">
            Words in the title, names, subjects, publisher, series or notes; or an ISBN, LCCN, call number or item barcode.
          </p>
        </div>
        <div>
          <label htmlFor={`${uid}-type`} className="block text-sm font-medium text-ink mb-1">
            Record type
          </label>
          <select
            id={`${uid}-type`}
            value={recordType}
            onChange={(e) => { setRecordType(e.target.value); setOffset(0); }}
            className={fieldClass}
          >
            <option value="">All types</option>
            {RECORD_TYPES.map((t) => (
              <option key={t.value} value={t.value}>{t.label}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor={`${uid}-sort`} className="block text-sm font-medium text-ink mb-1">Sort by</label>
          <select
            id={`${uid}-sort`}
            value={sort}
            onChange={(e) => { setSort(e.target.value as LibrarySort); setOffset(0); }}
            className={fieldClass}
          >
            {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[16rem_1fr] items-start">
      <section aria-labelledby={`${uid}-filters`} className="bg-parchment border border-lichen rounded-lg px-4 py-4 space-y-4">
        <h2 id={`${uid}-filters`} className="text-base font-semibold text-forest">Filters</h2>
        {chips.length > 0 && (
          <div>
            <ul aria-label="Filters in use" className="flex flex-wrap gap-2">
              {chips.map((c) => (
                <li key={c.key}>
                  <button
                    type="button"
                    onClick={() => { c.remove(); setOffset(0); }}
                    aria-label={`Remove filter ${c.label}`}
                    className={`inline-flex items-center gap-1 text-xs px-2 py-1 min-h-[32px] rounded-full bg-bark/10 text-ink ${focusRing}`}
                  >
                    {c.label}
                    <X size={12} aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
            <button type="button" onClick={clearFilters} className={`mt-2 text-sm text-bark underline rounded ${focusRing}`}>
              Clear all filters
            </button>
          </div>
        )}
        {facets ? (
          FACETS.map((f) => (
            <FacetGroup
              key={f}
              id={`${uid}-facet-${f}`}
              label={FACET_LABELS[f]}
              buckets={facets[f] ?? []}
              chosen={chosen[f]}
              onToggle={(v) => toggle(f, v)}
            />
          ))
        ) : data ? (
          <p className="text-xs text-archive">
            Counts by language, subject, name and location appear when the search index is running.
          </p>
        ) : null}
        <fieldset>
          <legend className="text-sm font-medium text-ink mb-1">Year</legend>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor={`${uid}-from`} className="block text-xs text-archive">From</label>
              <input id={`${uid}-from`} inputMode="numeric" value={yearFrom} onChange={(e) => setYearFrom(e.target.value)} className={fieldClass} />
            </div>
            <div>
              <label htmlFor={`${uid}-to`} className="block text-xs text-archive">To</label>
              <input id={`${uid}-to`} inputMode="numeric" value={yearTo} onChange={(e) => setYearTo(e.target.value)} className={fieldClass} />
            </div>
          </div>
        </fieldset>
        <div className="flex items-start gap-2">
          <input
            type="checkbox"
            id={`${uid}-available`}
            checked={available}
            onChange={(e) => { setAvailable(e.target.checked); setOffset(0); }}
            className="h-4 w-4 mt-0.5"
          />
          <label htmlFor={`${uid}-available`} className="text-sm text-ink">Only records with a copy available</label>
        </div>
      </section>

      <div className="min-w-0">

      {isLoading && !data ? (
        <div className="flex items-center justify-center min-h-[20vh]">
          <MadronaLoader label="Loading library records…" />
        </div>
      ) : error ? (
        <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 text-semantic-error">
          Could not load library records: {(error as Error).message}
        </p>
      ) : records.length === 0 ? (
        <div className="bg-parchment border border-lichen rounded-lg p-8 text-center">
          <h2 className="text-lg font-medium text-forest">
            {filtered ? 'No library records match' : 'No library records yet'}
          </h2>
        </div>
      ) : (
        <div className="bg-parchment border border-lichen rounded-lg overflow-x-auto">
          <table ref={tableRef} tabIndex={-1} className="w-full focus:outline-none focus-visible:ring-2 focus-visible:ring-bark/30">
            <caption className="sr-only">
              Library records by title{total > LIMIT ? `, showing ${first} to ${last} of ${total}` : ''}
            </caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Title</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Type</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Responsibility</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Publication</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Call number</th>
                <th scope="col" className="px-4 py-3 text-left text-sm font-medium text-ink">Items</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {records.map((r) => (
                <tr key={r.bib_record_id} className="align-top">
                  <th scope="row" className="px-4 py-3 text-left font-normal">
                    <Link
                      to={`/organizations/${orgId}/library/${r.bib_record_id}`}
                      className={`text-bark hover:text-copper-dark font-medium rounded ${focusRing}`}
                    >
                      {r.title || 'Untitled'}
                    </Link>
                    {r.subtitle && <div className="text-sm text-archive">{r.subtitle}</div>}
                  </th>
                  <td className="px-4 py-3 text-ink">{recordTypeLabel(r.record_type)}</td>
                  <td className="px-4 py-3 text-ink">{r.statement_of_responsibility || <span className="text-archive">Not recorded</span>}</td>
                  <td className="px-4 py-3 text-ink">{imprint(r) || <span className="text-archive">Not recorded</span>}</td>
                  <td className="px-4 py-3 text-ink">{r.call_number || <span className="text-archive">None</span>}</td>
                  <td className="px-4 py-3 text-ink">
                    {plural(r.item_count, 'item', 'items')}
                    {r.holding_count > 1 && <div className="text-sm text-archive">in {r.holding_count} holdings</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {data && total > 0 && (
        <form
          aria-label="Export as MARC"
          onSubmit={(e) => { e.preventDefault(); void doExport(); }}
          className="mt-6 bg-parchment border border-lichen rounded-lg px-6 py-4 flex flex-wrap items-end gap-4"
        >
          <div>
            <label htmlFor={`${uid}-format`} className="block text-sm font-medium text-ink mb-1">Export format</label>
            <select id={`${uid}-format`} value={exportFormat} onChange={(e) => setExportFormat(e.target.value as MarcFormat)} className={fieldClass}>
              <option value="marcxml">MARCXML (.xml)</option>
              <option value="marc">MARC 21 (.mrc)</option>
            </select>
          </div>
          <button type="submit" disabled={exporting} className={`btn btn-secondary flex items-center gap-2 min-h-[44px] ${focusRing}`}>
            <Download size={18} aria-hidden="true" />
            {exporting ? 'Exporting…' : filtered ? `Export ${plural(total, 'matching record', 'matching records')}` : `Export all ${plural(total, 'record', 'records')}`}
          </button>
          {exported && !exportError && (
            <a href={exported.url} download={exported.filename} className={`text-sm text-bark hover:text-copper-dark underline rounded ${focusRing}`}>
              Download {exported.filename} again
            </a>
          )}
          {exportError && <p role="alert" className="text-sm text-semantic-error basis-full">{exportError}</p>}
        </form>
      )}

      {data && total > LIMIT && (
        <nav aria-label="Library record pages" className="mt-6 flex items-center justify-between">
          <p className="text-sm text-archive">
            Showing {first} to {last} of {formatNumber(total)}
          </p>
          <div className="flex gap-2">
            <button type="button" onClick={() => goTo(Math.max(0, offset - LIMIT))} disabled={offset === 0} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
              Previous page
            </button>
            <button type="button" onClick={() => goTo(offset + LIMIT)} disabled={offset + LIMIT >= total} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
              Next page
            </button>
          </div>
        </nav>
      )}
      </div>
      </div>

      {hasPermission('library.edit') && (
        <div className="mt-8 text-sm text-archive flex flex-wrap items-center gap-3">
          <button type="button" onClick={() => void doReindex()} disabled={reindexing} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
            {reindexing ? 'Rebuilding…' : 'Rebuild search index'}
          </button>
          <span>Only needed if search results look out of date.</span>
          <p aria-live="polite" className="basis-full">{reindexMessage}</p>
        </div>
      )}
    </div>
  );
}
