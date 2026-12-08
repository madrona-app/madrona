/** The ways between the Library app and interlibrary loan, and into the latter. */
import type { ReactNode } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { HelmetProvider } from 'react-helmet-async';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuthContext } from '../../contexts/AuthContext';
import PatronHolds from '../../components/library/PatronHolds';
import RecordHolds from '../../components/library/RecordHolds';
import BorrowLayout from '../../pages/borrow/BorrowLayout';
import BridgeHomePage from '../../pages/bridge/BridgeHomePage';
import IllNewRequestPage from '../../pages/bridge/ill/IllNewRequestPage';
import IllSearchPage from '../../pages/bridge/ill/IllSearchPage';
import LibraryCatalogPage from '../../pages/discover/LibraryCatalogPage';
import LibraryRecordPublicPage from '../../pages/discover/LibraryRecordPublicPage';
import LibraryRecordsPage from '../../pages/library/LibraryRecordsPage';
import * as contentApi from '../../lib/api/content';
import * as discoverApi from '../../lib/api/discover';
import * as publicLibraryApi from '../../lib/api/discoverLibrary';
import * as illApi from '../../lib/api/ill';
import * as readersApi from '../../lib/api/illReaders';
import * as requestsApi from '../../lib/api/illRequests';
import * as libraryApi from '../../lib/api/library';
import { getNavCatalog } from '../../lib/navigationCatalog';
import { products, visibleNavItems } from '../../lib/navigationConfig';
import { borrowPath, illSearchPath, lookForRecord } from '../../lib/otherLibraries';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../pages/discover/libraryPatron/useLibraryPatronSession', () => ({
  useLibraryPatronSession: () => ({ enabled: false, features: {}, patron: null }),
}));
const some = vi.hoisted(() => <T extends object>(original: T, ...names: (keyof T)[]): T =>
  ({ ...original, ...Object.fromEntries(names.map((n) => [n, vi.fn()])) }));
vi.mock('../../lib/api/content', async (o) => some(await o<typeof contentApi>(), 'getPublicMenu'));
vi.mock('../../lib/api/discover', async (o) => some(await o<typeof discoverApi>(), 'getDiscoverInfo'));
vi.mock('../../lib/api/discoverLibrary', async (o) => some(await o<typeof publicLibraryApi>(), 'searchPublicLibrary', 'getPublicLibraryRecord'));
vi.mock('../../lib/api/ill', async (o) => some(await o<typeof illApi>(), 'searchIll', 'getIllMe', 'getIllLibraries'));
vi.mock('../../lib/api/illReaders', async (o) => some(await o<typeof readersApi>(), 'getReaderPages', 'getReaderSession'));
vi.mock('../../lib/api/illRequests', async (o) => some(await o<typeof requestsApi>(), 'routeIllRequest', 'placeIllRequest'));
vi.mock('../../lib/api/library', async (o) => some(await o<typeof libraryApi>(), 'getBibRecords', 'getLibraryHolds', 'getLibraryPatron'));

const ill = vi.mocked(illApi);
const requests = vi.mocked(requestsApi);
const library = vi.mocked(libraryApi);
const publicLibrary = vi.mocked(publicLibraryApi);

const STAFF = ['library.view', 'library.patrons.view', 'library.circulation.view', 'ill.view', 'ill.request'];
const grant = (...keys: string[]) => vi.mocked(usePermissionsHook.usePermissions).mockReturnValue({
  hasPermission: (k: string) => keys.includes(k), hasAnyPermission: (ks: string[]) => ks.some((k) => keys.includes(k)),
} as never);

function Where() {
  const { pathname, search } = useLocation();
  return <output data-testid="where">{pathname + search}</output>;
}
const where = () => screen.getByTestId('where').textContent;

function renderAt(path: string, routes: Record<string, ReactNode>, apps = ['bridge', 'library']) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <AuthContext.Provider value={{ hasAppAccess: (key: string) => apps.includes(key) } as never}>
      <HelmetProvider>
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              {Object.entries(routes).map(([at, element]) => <Route key={at} path={at} element={element} />)}
              <Route path="*" element={null} />
            </Routes>
            <Where />
          </MemoryRouter>
        </QueryClientProvider>
      </HelmetProvider>
    </AuthContext.Provider>,
  );
}

const MAPLE = { library_id: 'l1', name: 'Maple Library', code: 'MAPLE', borrows: true, lends: true, outside: false, is_active: true };

beforeEach(() => {
  vi.clearAllMocks();
  grant(...STAFF);
  ill.getIllMe.mockResolvedValue({ everything: true, libraries: [] });
  ill.getIllLibraries.mockResolvedValue({ items: [MAPLE], closures: [] } as never);
  vi.mocked(discoverApi.getDiscoverInfo).mockResolvedValue({ organization_name: 'Maple', borrow_pages: true } as never);
  vi.mocked(contentApi.getPublicMenu).mockResolvedValue({ items: [] } as never);
});

describe('where Bridge opens', () => {
  const open = async (page: string) => {
    const { unmount } = renderAt('/organizations/org/bridge', { '/organizations/:orgId/bridge': <BridgeHomePage /> });
    await waitFor(() => expect(where()).toBe(`/organizations/org/bridge/${page}`));
    unmount();
  };

  it('is interlibrary loan, for those who work on it', async () => {
    grant('ill.view', 'runs.view');
    await open('ill/requests');
    expect(ill.getIllMe).not.toHaveBeenCalled();
    grant('ill.view', 'pipelines.view');
    await open('ill/requests');
  });

  it('is the pipeline, if the organization has no libraries lending, or they can’t be read', async () => {
    grant('ill.view', 'pipelines.view');
    ill.getIllLibraries.mockResolvedValue({ items: [], closures: [] });
    await open('pipeline');
    ill.getIllMe.mockRejectedValue(new Error('No'));
    await open('pipeline');
    grant('pipelines.view');
    await open('pipeline');
    grant('runs.view');
    await open('runs');
  });
});

describe('the menus', () => {
  const labels = (id: string, apps = ['bridge', 'library']) => visibleNavItems(products.find((p) => p.id === id)!.items, {
    hasPermission: usePermissionsHook.usePermissions().hasPermission, hasAppAccess: (key) => apps.includes(key),
  }).flatMap((i) => [i.label, ...(i.children ?? []).map((c) => `${i.label} › ${c.label}`)]);

  it('have interlibrary loan first in Bridge, and nothing there by the name of another', () => {
    const bridge = labels('bridge');
    expect(bridge[0]).toBe('Interlibrary loan');
    expect(bridge).not.toContain('Pipeline');
    expect(bridge).not.toContain('Search');
    expect(bridge).not.toContain('Reports');
  });

  it('have it on the Library desk, for those who can use it', () => {
    expect(labels('library')).toContain('Desk › Interlibrary loan');
    expect(labels('library', ['library'])).not.toContain('Desk › Interlibrary loan');
    grant('library.circulation.view');
    expect(labels('library')).not.toContain('Desk › Interlibrary loan');
    // It is Bridge's page: listed once.
    expect(getNavCatalog().filter((e) => e.pathPattern.endsWith('/bridge/ill/requests')).map((e) => e.id)).toEqual(['bridge:ill-requests']);
  });
});

describe('what to look for elsewhere', () => {
  it('is in the address', () => {
    expect(borrowPath('maple')).toBe('/borrow/maple');
    expect(borrowPath('maple', { q: ' a & b ' })).toBe('/borrow/maple?q=a+%26+b');
    expect(illSearchPath('org', { q: 'x'.repeat(400) }, 'p1')).toBe(`/organizations/org/bridge/ill/search?q=${'x'.repeat(300)}&patron=p1`);
  });

  it('is a record’s title and author, without their dates', () => {
    const names = [{ heading: 'Press, A', role: 'publisher' }, { heading: 'Morrison, Toni, 1931-2019', role: 'author' }];
    expect(lookForRecord({ title: 'Beloved', names })).toEqual({ title: 'Beloved', author: 'Morrison, Toni' });
    expect(lookForRecord({ title: null })).toEqual({ title: '', author: '' });
  });
});

describe('in the public catalog', () => {
  const routes = { '/c/:orgSlug/library': <LibraryCatalogPage />, '/c/:orgSlug/library/:recordId': <LibraryRecordPublicPage /> };
  const found = (...titles: string[]) => publicLibrary.searchPublicLibrary.mockResolvedValue({
    items: titles.map((title) => ({ bib_record_id: title, title, record_type: 'book', copies: 1, available: 1 })), total: titles.length, limit: 20, offset: 0, facets: null,
  } as never);
  const record = (...statuses: string[]) => publicLibrary.getPublicLibraryRecord.mockResolvedValue({
    bib_record_id: 'r1', title: 'Beloved', record_type: 'book', names: [{ heading: 'Morrison, Toni, 1931-2019', role: 'author' }], subjects: [], copy_notes: [], images: [],
    holdings: [{ location: 'Main', call_number: null, holdings_statement: null, public_note: null,
      items: statuses.map((status) => ({ status, status_label: status, restrictions: [], images: [], location: 'Main', call_number: null })) }],
  } as never);

  it('other libraries are offered when nothing is found, and after what is', async () => {
    found();
    const { container, unmount } = renderAt('/c/maple/library?q=beloved', routes);
    expect(await screen.findByText('No records match. Try fewer words or fewer filters.')).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: 'Search other libraries' })).toHaveAttribute('href', '/borrow/maple?q=beloved');
    expect((await checkA11y(container)).violations).toEqual([]);
    unmount();
    found('Beloved');
    renderAt('/c/maple/library?q=beloved', routes);
    expect(await screen.findByRole('link', { name: 'Search other libraries for “beloved”' })).toHaveAttribute('href', '/borrow/maple?q=beloved');
  });

  it('they’re offered for a title with no copy in', async () => {
    record('checked_out');
    const { unmount } = renderAt('/c/maple/library/r1', routes);
    expect(await screen.findByRole('link', { name: 'search other libraries' })).toHaveAttribute('href', '/borrow/maple?title=Beloved&author=Morrison%2C+Toni');
    unmount();
    for (const copies of [['checked_out', 'available'], []]) {
      record(...copies);
      const shown = renderAt('/c/maple/library/r1', routes);
      await screen.findByRole('heading', { name: 'Where to find it' });
      expect(screen.queryByRole('link', { name: /other libraries/ })).not.toBeInTheDocument();
      shown.unmount();
    }
  });

  it('they aren’t where readers can’t borrow from them', async () => {
    vi.mocked(discoverApi.getDiscoverInfo).mockResolvedValue({ organization_name: 'Maple', borrow_pages: false } as never);
    found();
    const { unmount } = renderAt('/c/maple/library?q=beloved', routes);
    await screen.findByText(/No records match/);
    expect(screen.queryByRole('link', { name: /other libraries/ })).not.toBeInTheDocument();
    unmount();
    record('checked_out');
    renderAt('/c/maple/library/r1', routes);
    await screen.findByRole('heading', { name: 'Where to find it' });
    expect(screen.queryByRole('link', { name: /other libraries/ })).not.toBeInTheDocument();
  });

  it('is linked to from readers’ pages, if there is one', async () => {
    const readers = vi.mocked(readersApi);
    readers.getReaderSession.mockResolvedValue({ reader: null });
    readers.getReaderPages.mockResolvedValue({ name: 'Maple', note: null, libraries: [], library_catalog: true });
    const { unmount } = renderAt('/borrow/maple', { '/borrow/:orgSlug': <BorrowLayout /> });
    expect(await screen.findByRole('link', { name: 'Library catalog' })).toHaveAttribute('href', '/c/maple/library');
    unmount();
    readers.getReaderPages.mockResolvedValue({ name: 'Maple', note: null, libraries: [], library_catalog: false });
    renderAt('/borrow/maple', { '/borrow/:orgSlug': <BorrowLayout /> });
    expect(await screen.findByRole('link', { name: 'My requests' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Library catalog' })).not.toBeInTheDocument();
  });
});

describe('in the Library app', () => {
  const catalog = { '/organizations/:orgId/library': <LibraryRecordsPage /> };
  const search = async (apps?: string[]) => {
    const shown = renderAt('/organizations/org/library', catalog, apps);
    fireEvent.change(await screen.findByRole('searchbox'), { target: { value: 'beloved' } });
    await screen.findByRole('heading', { name: 'No library records match' });
    return shown;
  };
  beforeEach(() => {
    library.getBibRecords.mockResolvedValue({ items: [], total: 0, limit: 25, offset: 0, facets: null } as never);
    library.getLibraryHolds.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 } as never);
  });

  it('staff look elsewhere for what the catalog doesn’t have', async () => {
    const { unmount } = await search();
    expect(screen.getByRole('link', { name: 'Search other libraries' })).toHaveAttribute('href', '/organizations/org/bridge/ill/search?q=beloved');
    unmount();
    const without = await search(['library']);
    expect(screen.queryByRole('link', { name: 'Search other libraries' })).not.toBeInTheDocument();
    without.unmount();
    grant('library.view');
    await search();
    expect(screen.queryByRole('link', { name: 'Search other libraries' })).not.toBeInTheDocument();
  });

  it('and for what a patron is waiting for', async () => {
    const at = {
      '/patron': <PatronHolds orgId="org" patronId="p1" canPlace />,
      '/record': <RecordHolds orgId="org" recordId="r1" title="Beloved" holdings={[]} names={[{ heading: 'Morrison, Toni', role: 'author' }] as never} />,
    };
    const { unmount } = renderAt('/patron', at);
    expect(await screen.findByRole('link', { name: 'Borrow from another library' })).toHaveAttribute('href', '/organizations/org/bridge/ill/search?patron=p1');
    unmount();
    const record = renderAt('/record', at);
    expect(await screen.findByRole('link', { name: 'Other libraries that have it' })).toHaveAttribute(
      'href', '/organizations/org/bridge/ill/search?title=Beloved&author=Morrison%2C+Toni');
    record.unmount();
    // Who may only look can't ask for a patron.
    grant('library.circulation.view', 'ill.view');
    renderAt('/patron', at);
    expect(await screen.findByText('No holds.')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Borrow from another library' })).not.toBeInTheDocument();
  });
});

describe('asking for a patron', () => {
  const GRACE = { patron_id: 'p1', given_names: 'Grace', family_name: 'O’Brien', card_number: '2100', email: 'grace@example.org', phone: '555-0100' };
  const EMMA = {
    key: 'emma', title: 'Emma', subtitle: null, author: 'Austen, Jane', format: 'book', format_label: 'Book', year: 1999, first_year: 1999, edition: null,
    publisher: null, language: null, isbns: [], lccn: null, oclc: null, summary: null, subjects: [], libraries: 1, available_at: 1,
    holdings: [{ library_id: 'l2', library: 'Oak', code: 'OAK', connection_id: 'c', record_id: '1', call_number: null, location: null, copies: 1, available: 1, status: 'available', due: null }],
  };
  const pages = {
    '/organizations/:orgId/bridge/ill/search': <IllSearchPage />,
    '/organizations/:orgId/bridge/ill/requests/new': <IllNewRequestPage />,
  };
  const at = '/organizations/org/bridge/ill';
  beforeEach(() => {
    library.getLibraryPatron.mockResolvedValue(GRACE as never);
    ill.searchIll.mockImplementation((_at, _q, onResults) => {
      onResults({ titles: [EMMA], total: 1, searching: 0, more: false, done: true, catalogs: [{ connection_id: 'c', name: 'Oak', shared: false, state: 'found', found: 1, shown: 1, message: null }] } as never);
      return Promise.resolve();
    });
    requests.routeIllRequest.mockResolvedValue({ lenders: [], left_out: [] });
    requests.placeIllRequest.mockResolvedValue({ request_id: 'r1', number: 12 } as never);
  });

  it('fills in who it’s for, through the search', async () => {
    const { container } = renderAt(`${at}/search?patron=p1`, pages);
    expect(await screen.findByRole('link', { name: 'Grace O’Brien' })).toHaveAttribute('href', '/organizations/org/library/patrons/p1');
    expect(screen.getByRole('link', { name: 'Type the request in' })).toHaveAttribute('href', `${at}/requests/new?patron=p1`);
    fireEvent.change(screen.getByLabelText('Title, author, subject or ISBN'), { target: { value: 'emma' } });
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(where()).toBe(`${at}/search?q=emma&patron=p1`);
    fireEvent.click(await screen.findByRole('button', { name: 'Request' }));
    expect(await screen.findByLabelText('Name')).toHaveValue('Grace O’Brien');
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(await screen.findByRole('button', { name: 'Place the request' }));
    await screen.findByRole('link', { name: 'See request 12' });
    expect(requests.placeIllRequest).toHaveBeenCalledWith('org', expect.objectContaining({
      title: 'Emma', patron_name: 'Grace O’Brien', patron_barcode: '2100', patron_email: 'grace@example.org', patron_phone: '555-0100',
    }));
    fireEvent.click(screen.getByRole('link', { name: 'Not for them' }));
    expect(where()).toBe(`${at}/search?q=emma`);
    expect(screen.queryByRole('link', { name: 'Grace O’Brien' })).not.toBeInTheDocument();
  });

  it('or typing it in', async () => {
    renderAt(`${at}/requests/new?patron=p1`, pages);
    expect(await screen.findByLabelText('Card number')).toHaveValue('2100');
    expect(screen.getByRole('link', { name: 'Search first' })).toHaveAttribute('href', `${at}/search?patron=p1`);
    fireEvent.click(screen.getByRole('link', { name: 'Not for them' }));
    await waitFor(() => expect(screen.getByLabelText('Card number')).toHaveValue(''));
  });

  it('says if they can’t be found, and asks nothing of those who may not see patrons', async () => {
    library.getLibraryPatron.mockRejectedValue(new Error('Gone'));
    const { unmount } = renderAt(`${at}/search?patron=p1`, pages);
    expect(await screen.findByText(/The patron couldn’t be found/)).toBeInTheDocument();
    unmount();
    library.getLibraryPatron.mockClear();
    grant('ill.view', 'ill.request');
    renderAt(`${at}/requests/new?patron=p1`, pages);
    expect(await screen.findByLabelText('Card number')).toHaveValue('');
    expect(library.getLibraryPatron).not.toHaveBeenCalled();
  });
});
