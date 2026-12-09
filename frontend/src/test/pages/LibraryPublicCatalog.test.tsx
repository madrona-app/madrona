import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { HelmetProvider } from 'react-helmet-async';
import LibraryCatalogPage from '../../pages/discover/LibraryCatalogPage';
import LibraryRecordPublicPage from '../../pages/discover/LibraryRecordPublicPage';
import * as discoverApi from '../../lib/api/discover';
import * as contentApi from '../../lib/api/content';
import * as catalogApi from '../../lib/api/discoverLibrary';
import * as patronApi from '../../lib/api/discoverLibraryPatron';
import { takeReturn } from '../../pages/discover/libraryPatron/patronText';
import { ApiError } from '../../lib/apiClient';
import { checkA11y } from '../a11y';
import type { PublicLibraryRecord, PublicLibrarySearch } from '../../lib/api/discoverLibrary';

vi.mock('../../lib/api/discover', () => ({ getDiscoverInfo: vi.fn() }));
vi.mock('../../lib/api/content', () => ({ getPublicMenu: vi.fn() }));
vi.mock('../../lib/api/discoverLibrary', () => ({ searchPublicLibrary: vi.fn(), getPublicLibraryRecord: vi.fn() }));
// The library here takes no requests from its catalog (libraryPatron tests cover that).
vi.mock('../../lib/api/discoverLibraryPatron', () => ({
  OFF_SESSION: { enabled: false, features: { renewals: false, holds: false, requests: false }, note: null, closed: { weekdays: [], closures: [] }, patron: null },
  NO_FEATURES: { renewals: false, holds: false, requests: false },
  getLibraryPatronSession: vi.fn().mockResolvedValue({ enabled: false, features: { renewals: false, holds: false, requests: false }, note: null, closed: { weekdays: [], closures: [] }, patron: null }),
}));

const api = vi.mocked(catalogApi);

const RESULTS: PublicLibrarySearch = {
  items: [
    {
      bib_record_id: 'r1', title: 'A public book', subtitle: 'with a subtitle', statement_of_responsibility: 'Ann Writer',
      record_type: 'book', edition: '2nd ed.', place: 'New York', publisher: 'Example Press', date_display: '2001',
      cover_url: 'https://img/cover.jpg', copies: 2, available: 1,
    },
    {
      bib_record_id: 'r2', title: 'Braille primer', subtitle: null, statement_of_responsibility: null,
      record_type: 'braille', edition: null, place: null, publisher: null, date_display: null,
      cover_url: null, copies: 0, available: 0,
    },
  ],
  total: 45, limit: 20, offset: 0,
  facets: { subject: [{ value: 'Examples', count: 7 }], language: [{ value: 'English', count: 40 }], name: [], location: [] },
};

/** Where the holding is: a copy with nothing of its own. */
const SHELVED = { location: 'Main, Reading Room', temporary_location: null, call_number: 'QA1 c.1', material_type: null };

const RECORD: PublicLibraryRecord = {
  bib_record_id: 'r1', title: 'A public book', subtitle: null, statement_of_responsibility: 'Ann Writer',
  record_type: 'book', edition: null, place: 'New York', publisher: 'Example Press', date_display: '2001',
  extent: '312 pages', series_statement: null, language: 'English', isbn: '9780000000002', issn: null, lccn: null,
  oclc_number: null, call_number: 'QA1', format_notes: null, notes: 'Includes index.',
  names: [{ heading: 'Writer, Ann', role: 'author' }],
  subjects: ['Examples', 'Made-up things'],
  holdings: [{
    location: 'Main, Reading Room', call_number: 'QA1 c.1', holdings_statement: 'v.1-2', public_note: 'Ask at the desk',
    items: [
      { copy_number: null, enumeration: 'v.1', chronology: null, ...SHELVED, status: 'available', status_label: 'Available',
        restrictions: [], images: [] },
      { copy_number: '2', enumeration: 'v.2', chronology: null, ...SHELVED, status: 'checked_out', status_label: 'Checked out',
        restrictions: ['Library use only'], images: [] },
    ],
  }],
  copy_notes: [],
  images: [{ url: 'https://img/cover-large.jpg', thumbnail_url: null, caption: 'Front cover', alt_text: 'A blue cover', usage_type: 'cover' }],
};

function Where() {
  const loc = useLocation();
  return <p data-testid="where">{loc.pathname}{loc.search}</p>;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <HelmetProvider>
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/c/:orgSlug/library" element={<><LibraryCatalogPage /><Where /></>} />
            <Route path="/c/:orgSlug/library/:recordId" element={<><LibraryRecordPublicPage /><Where /></>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </HelmetProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(discoverApi.getDiscoverInfo).mockResolvedValue({ organization_name: 'Test Museum', library_catalog: true } as never);
  vi.mocked(contentApi.getPublicMenu).mockResolvedValue({ items: [] } as never);
  api.searchPublicLibrary.mockResolvedValue(RESULTS);
  api.getPublicLibraryRecord.mockResolvedValue(RECORD);
});

describe('the way to a patron account', () => {
  const session = (patron: object | null) => vi.mocked(patronApi.getLibraryPatronSession).mockResolvedValueOnce({
    ...patronApi.OFF_SESSION, enabled: true, patron,
  } as never);
  const GRACE = { display_name: 'Grace Hopper', card_number: 'R-9', registration_current: true, blocked: false };

  it('is on the search page, and signing in comes back to the search', async () => {
    session(null);
    const { container } = renderAt('/c/test-museum/library?q=trees&available=1');
    const nav = await screen.findByRole('navigation', { name: 'Your library account' });
    const link = within(nav).getByRole('link', { name: 'Sign in to your account' });
    expect(link).toHaveAttribute('href', '/c/test-museum/library/patron/sign-in');
    await screen.findByRole('region', { name: '45 records' });
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(link);
    expect(takeReturn('test-museum')).toBe('/c/test-museum/library?q=trees&available=1');
  });

  it.each(['/c/test-museum/library', '/c/test-museum/library/r1'])('says who is signed in, on %s', async (path) => {
    session(GRACE);
    renderAt(path);
    const nav = await screen.findByRole('navigation', { name: 'Your library account' });
    expect(nav).toHaveTextContent('Signed in as Grace Hopper');
    expect(within(nav).getByRole('link', { name: 'My account' })).toHaveAttribute('href', '/c/test-museum/library/patron/account');
    expect(within(nav).queryByRole('link', { name: /Sign in/ })).not.toBeInTheDocument();
  });

  it('is on a record the library takes neither holds nor requests for', async () => {
    session(null);
    renderAt('/c/test-museum/library/r1');
    fireEvent.click(await screen.findByRole('link', { name: 'Sign in to your account' }));
    expect(takeReturn('test-museum')).toBe('/c/test-museum/library/r1');
  });

  it('is nowhere while the library offers no accounts', async () => {
    renderAt('/c/test-museum/library');
    await screen.findByRole('region', { name: '45 records' });
    expect(screen.queryByRole('navigation', { name: 'Your library account' })).not.toBeInTheDocument();
  });
});

const lastQuery = () => api.searchPublicLibrary.mock.calls.at(-1)?.[1];

describe('LibraryCatalogPage', () => {
  it('lists records with what each is and whether a copy is available', async () => {
    const { container } = renderAt('/c/test-museum/library');
    expect(await screen.findByRole('heading', { level: 1, name: 'Library catalog' })).toBeInTheDocument();
    // The page's content is its main landmark, apart from the site's header and footer.
    expect(within(screen.getByRole('main')).getByRole('heading', { level: 1, name: 'Library catalog' })).toBeInTheDocument();
    const results = await screen.findByRole('region', { name: '45 records' });
    const first = within(results).getByRole('article', { name: 'A public book: with a subtitle' });
    expect(within(first).getByRole('link', { name: 'A public book: with a subtitle' })).toHaveAttribute('href', '/c/test-museum/library/r1');
    expect(within(first).getByText('Book · 2nd ed. · New York: Example Press, 2001')).toBeInTheDocument();
    expect(within(first).getByText('1 of 2 copies available')).toBeInTheDocument();
    expect(within(results).getByText('No copies listed')).toBeInTheDocument();
    // On a phone, the filters are folded away.
    const filters = screen.getByRole('button', { name: 'Filters' });
    expect(filters).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(filters);
    expect(filters).toHaveAttribute('aria-expanded', 'true');
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('45 records. Page 1 of 3.'));
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('keeps the search and filters in the URL', async () => {
    renderAt('/c/test-museum/library');
    fireEvent.change(await screen.findByRole('searchbox', { name: 'Search the library catalog' }), { target: { value: 'walking' } });
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    await waitFor(() => expect(lastQuery()).toMatchObject({ q: 'walking', offset: 0 }));
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Examples (7)' }));
    await waitFor(() => expect(lastQuery()).toMatchObject({ q: 'walking', subject: ['Examples'] }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Braille' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Available now' }));
    await waitFor(() => expect(lastQuery()).toMatchObject({ record_type: ['braille'], available: true }));
    expect(screen.getByTestId('where')).toHaveTextContent('/c/test-museum/library?q=walking&subject=Examples&type=braille&available=1');
    fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
    await waitFor(() => expect(lastQuery()).toMatchObject({ offset: 20 }));
  });

  it('reads a shared URL', async () => {
    renderAt('/c/test-museum/library?q=braille&subject=Examples&page=2&sort=year_desc');
    await waitFor(() => expect(lastQuery()).toMatchObject({ q: 'braille', subject: ['Examples'], offset: 20, sort: 'year_desc' }));
    expect(await screen.findByRole('searchbox', { name: 'Search the library catalog' })).toHaveValue('braille');
  });

  it('a catalog that is not public', async () => {
    api.searchPublicLibrary.mockRejectedValue(new ApiError('Catalog not found', 404, 'not_found'));
    renderAt('/c/test-museum/library');
    expect(await screen.findByRole('heading', { name: 'This catalog is not available' })).toBeInTheDocument();
  });
});

describe('LibraryRecordPublicPage', () => {
  it('shows the description, copies and images, and links names and subjects to searches', async () => {
    const { container } = renderAt('/c/test-museum/library/r1');
    expect(await screen.findByRole('heading', { level: 1, name: 'A public book' })).toBeInTheDocument();
    expect(within(screen.getByRole('main')).getByRole('heading', { level: 1, name: 'A public book' })).toBeInTheDocument();
    expect(screen.getByText('ISBN')).toBeInTheDocument();
    expect(screen.getByText('Includes index.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Writer, Ann' })).toHaveAttribute('href', '/c/test-museum/library?name=Writer%2C+Ann');
    expect(screen.getByRole('link', { name: 'Made-up things' })).toHaveAttribute('href', '/c/test-museum/library?subject=Made-up+things');
    const copies = screen.getByRole('table', { name: 'Main, Reading Room · QA1 c.1 (v.1-2)' });
    expect(within(copies).getByRole('rowheader', { name: 'v.2, copy 2' })).toBeInTheDocument();
    expect(within(copies).getByText('Checked out · Library use only')).toBeInTheDocument();
    // Whether there's one to be had comes first.
    expect(screen.getByText('1 of 2 copies available').compareDocumentPosition(copies)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(screen.getByText('Ask at the desk')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'A blue cover' })).toHaveAttribute('src', 'https://img/cover-large.jpg');
    expect(screen.getByRole('link', { name: 'Library catalog' })).toHaveAttribute('href', '/c/test-museum/library');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('gives search engines schema.org data, which no value can break out of', async () => {
    api.getPublicLibraryRecord.mockResolvedValue({ ...RECORD, title: 'Odd </script><b>title' });
    renderAt('/c/test-museum/library/r1');
    await screen.findByRole('heading', { level: 1, name: /Odd/ });
    const script = await waitFor(() => {
      const el = document.head.querySelector('script[type="application/ld+json"]');
      if (!el) throw new Error('no JSON-LD yet');
      return el;
    });
    expect(script.textContent).not.toContain('</script>');
    const data = JSON.parse(script.textContent!);
    expect(data).toMatchObject({
      '@type': 'Book', name: 'Odd </script><b>title', isbn: '9780000000002',
      author: [{ '@type': 'Person', name: 'Writer, Ann' }], about: ['Examples', 'Made-up things'],
    });
  });

  it('says where a copy is when it is not with the rest of its holding', async () => {
    const copies = () => screen.getByRole('table', { name: 'Main, Reading Room · QA1 c.1 (v.1-2)' });
    const first = renderAt('/c/test-museum/library/r1');
    await screen.findByRole('heading', { level: 1, name: 'A public book' });
    expect(within(copies()).queryByRole('columnheader', { name: 'Where' })).not.toBeInTheDocument();
    first.unmount();

    api.getPublicLibraryRecord.mockResolvedValue({
      ...RECORD,
      holdings: [{
        ...RECORD.holdings[0],
        items: [
          { ...RECORD.holdings[0].items[0], location: 'Annex', call_number: 'QA1 c.3', material_type: 'Braille volume' },
          { ...RECORD.holdings[0].items[1], temporary_location: 'Exhibition Hall' },
        ],
      }],
    });
    const { container } = renderAt('/c/test-museum/library/r1');
    await screen.findByRole('heading', { level: 1, name: 'A public book' });
    expect(within(copies()).getByRole('columnheader', { name: 'Where' })).toBeInTheDocument();
    const rows = within(copies()).getAllByRole('row').slice(1);
    expect(within(rows[0]).getByRole('rowheader', { name: 'v.1 Braille volume' })).toBeInTheDocument();
    expect(within(rows[0]).getByRole('cell', { name: 'Annex · QA1 c.3' })).toBeInTheDocument();
    expect(within(rows[1]).getByRole('cell', { name: 'Main, Reading Room · QA1 c.1 Temporarily at Exhibition Hall' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('shows notes about the library\'s copies, and photographs of a copy', async () => {
    api.getPublicLibraryRecord.mockResolvedValue({
      ...RECORD,
      names: [...RECORD.names, { heading: 'Collector, Made Up', role: 'former_owner' }],
      holdings: [{
        ...RECORD.holdings[0],
        items: [
          { ...RECORD.holdings[0].items[0], images: [
            { url: 'https://img/plate.jpg', thumbnail_url: 'https://img/plate-t.jpg', caption: null, alt_text: null, usage_type: 'bookplate' },
          ] },
          RECORD.holdings[0].items[1],
        ],
      }],
      copy_notes: [
        { note_type: 'provenance', label: 'Provenance', text: 'Bookplate of a made-up collector.', applies_to: 'v.1' },
        { note_type: 'binding', label: 'Binding', text: 'Contemporary calf.', applies_to: null },
      ],
    });
    const { container } = renderAt('/c/test-museum/library/r1');
    const section = await screen.findByRole('region', { name: "About the library's copies" });
    expect(within(section).getByText('Provenance (v.1)')).toBeInTheDocument();
    expect(within(section).getByText('Bookplate of a made-up collector.')).toBeInTheDocument();
    expect(within(section).getByText('Binding')).toBeInTheDocument();
    // A former owner is listed with its role in words, and is a search like any name.
    expect(screen.getByRole('link', { name: 'Collector, Made Up' })).toBeInTheDocument();
    expect(screen.getByText('(former owner)')).toBeInTheDocument();
    const photo = screen.getByRole('img', { name: 'Bookplate of v.1' });
    expect(photo).toHaveAttribute('src', 'https://img/plate-t.jpg');
    expect(screen.getByRole('link', { name: 'Bookplate of v.1' })).toHaveAttribute('href', 'https://img/plate.jpg');
    expect(screen.getByText('Photographs of v.1')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    // Former owners are the copy's history: not contributors to the work for search engines.
    const script = await waitFor(() => {
      const el = document.head.querySelector('script[type="application/ld+json"]');
      if (!el) throw new Error('no JSON-LD yet');
      return el;
    });
    expect(JSON.parse(script.textContent!).contributor).toBeUndefined();
  });

  it('has no copy notes section when there are none', async () => {
    renderAt('/c/test-museum/library/r1');
    await screen.findByRole('heading', { level: 1, name: 'A public book' });
    expect(screen.queryByRole('region', { name: "About the library's copies" })).not.toBeInTheDocument();
  });

  it('a record that is not in the catalog', async () => {
    api.getPublicLibraryRecord.mockRejectedValue(new ApiError('Record not found', 404, 'not_found'));
    renderAt('/c/test-museum/library/r9');
    expect(await screen.findByRole('heading', { name: 'This record is not in the catalog' })).toBeInTheDocument();
  });
});
