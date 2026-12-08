/**
 * BorrowSearchPage — readers search every library, and ask their own for what
 * it doesn't have.
 *
 * Route: /borrow/:orgSlug   (?q, title, author, subject, isbn)
 * Backend: routers/ill_readers.py.
 */
import { useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { illQueryIsEmpty, type IllTitle } from '../../lib/api/ill';
import { readerSearchAt, type Reader, type ReaderLibrary, type ReaderPlaced } from '../../lib/api/illReaders';
import { firstField, useFocusWhenLost } from '../../lib/focusWhenLost';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import IllSearchForm from '../../components/bridge/IllSearchForm';
import IllSearchResults from '../../components/bridge/IllSearchResults';
import { Labelled, Section } from '../../components/bridge/illUi';
import { button, fieldClass, linkClass } from '../../components/bridge/illStyles';
import { paramsOf, queryOf } from '../../components/bridge/illResults';
import ReaderRequestForm from './ReaderRequestForm';
import { useMyLibrary, useReader, useReaderPages } from './useReaders';

interface AskProps {
  slug: string;
  libraries: ReaderLibrary[];
  library: ReaderLibrary | null;
  onLibrary: (id: string) => void;
  reader: Reader | null;
  title?: IllTitle;
  /** The id of what names it. */
  titleId?: string;
}

/** A button that becomes the form that asks, and then what came of it. */
function Ask({ title, titleId, ...form }: AskProps) {
  const [open, setOpen] = useState(false);
  const [placed, setPlaced] = useState<ReaderPlaced | null>(null);
  const areaRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  useFocusWhenLost(`${open} ${placed?.request.request_id}`, () => (open
    ? firstField(areaRef.current)
    : placed ? areaRef.current?.querySelector<HTMLElement>('a') : buttonRef.current));
  return (
    <div ref={areaRef} className="mt-3">
      <p role="status" className="text-sm text-ink mb-2 empty:mb-0">
        {placed && (
          <>
            You’ve asked for {title ? 'it' : `“${placed.request.title}”`}.{' '}
            {placed.emailed && 'An email with a link to your request is on its way. '}
            <Link to={`/borrow/${form.slug}/requests/${placed.request.request_id}#${placed.key}`} className={linkClass}>See where it is</Link>
          </>
        )}
      </p>
      {open ? (
        <div className={title ? 'border border-lichen rounded-lg p-4' : undefined}>
          <ReaderRequestForm {...form} title={title} onCancel={() => setOpen(false)}
            onPlaced={(made) => { setPlaced(made); setOpen(false); }} />
        </div>
      ) : (!placed || !title) && (
        <button ref={buttonRef} type="button" aria-describedby={titleId} className={button.secondary}
          onClick={() => { setPlaced(null); setOpen(true); }}>
          Ask for it
        </button>
      )}
    </div>
  );
}

/** What a reader can do about a title, given which library is theirs. */
function About(props: Required<AskProps>) {
  const { library, title } = props;
  const own = library && title.holdings.find((h) => h.library_id === library.library_id);
  const others = title.holdings.some((h) => h.library_id !== library?.library_id && h.status !== 'not_lent');
  if (own?.status === 'available') {
    return (
      <p className="mt-3 text-sm text-ink">
        <span className="font-medium">{library!.name} has this in now.</span> You can get it there.
      </p>
    );
  }
  return (
    <>
      {own && <p className="mt-3 text-sm text-ink">{library!.name} has this too{own.status === 'out' && ', but it’s checked out'}.</p>}
      {library && !library.requests
        ? <p className="mt-3 text-sm text-ink">To borrow it from another library, ask the staff at {library.name}.</p>
        : others && <Ask {...props} />}
    </>
  );
}

export default function BorrowSearchPage() {
  const { orgSlug = '' } = useParams<{ orgSlug: string }>();
  const [params, setParams] = useSearchParams();
  const { data: pages } = useReaderPages(orgSlug);
  const { reader } = useReader(orgSlug);
  const libraries = pages?.libraries ?? [];
  const { library, choose } = useMyLibrary(orgSlug, libraries, reader);
  const query = queryOf(params);
  const key = JSON.stringify(query);
  const ask = { slug: orgSlug, libraries, library, onLibrary: choose, reader };
  return (
    <>
      <h1 className="text-2xl font-semibold text-ink">Borrow from any library</h1>
      <p className="text-ink mt-1 mb-4">
        Search {libraries.length === 1 ? 'the library' : `all ${formatNumber(libraries.length)} libraries`} at once. What yours
        doesn’t have can be sent to it.
      </p>
      {pages?.note && <p className="bg-parchment border border-lichen rounded-lg px-6 py-3 mb-4 whitespace-pre-line">{pages.note}</p>}
      <div className="mb-4 max-w-md">
        {reader ? <p>Your library: <span className="font-medium">{reader.library}</span></p> : (
          <Labelled label="Your library" hint="Where you have a card.">
            {(ids) => (
              <select {...ids} value={library?.library_id ?? ''} className={fieldClass} onChange={(e) => choose(e.target.value)}>
                <option value="">Choose your library</option>
                {libraries.map((l) => <option key={l.library_id} value={l.library_id}>{l.name}</option>)}
              </select>
            )}
          </Labelled>
        )}
        {library?.closed_until && <p className="text-sm text-ink mt-1">It’s closed until after {formatDayShort(library.closed_until)}.</p>}
      </div>
      <IllSearchForm query={query} onSearch={(q) => setParams(paramsOf(q))} />
      {!illQueryIsEmpty(query) && (
        <IllSearchResults key={key} at={readerSearchAt(orgSlug)} query={query}>
          {(title, titleId) => <About {...ask} title={title} titleId={titleId} />}
        </IllSearchResults>
      )}
      {libraries.some((l) => l.requests) && library?.requests !== false && (
        <div className="mt-8">
          <Section title="Can’t find it?" intro="Tell your library what you’d like, and it will see who has it.">
            <Ask {...ask} />
          </Section>
        </div>
      )}
    </>
  );
}
