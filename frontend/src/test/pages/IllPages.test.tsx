import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within, act } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import IllSearchPage from '../../pages/library/ill/IllSearchPage';
import IllConnectionPage from '../../pages/library/ill/IllConnectionPage';
import IllConnectionsPage from '../../pages/library/ill/IllConnectionsPage';
import IllLibrariesPage from '../../pages/library/ill/IllLibrariesPage';
import IllLibraryPage from '../../pages/library/ill/IllLibraryPage';
import IllSpreadsheetPage from '../../pages/library/ill/IllSpreadsheetPage';
import * as illApi from '../../lib/api/ill';
import * as requestsApi from '../../lib/api/illRequests';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { ApiError } from '../../lib/apiClient';
import { saveFile } from '../../lib/saveFile';
import { checkA11y } from '../a11y';
import type { IllCatalog, IllDirectoryLoad, IllHolding, IllLibrary, IllResults, IllSavedConnection, IllTitle } from '../../lib/api/ill';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/ill', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/ill')>()),
  searchIll: vi.fn(), getIllMe: vi.fn(), getIllLibraries: vi.fn(), getIllLibrary: vi.fn(), addIllLibrary: vi.fn(),
  updateIllLibrary: vi.fn(), deleteIllLibrary: vi.fn(), setIllStaff: vi.fn(), addIllClosure: vi.fn(),
  removeIllClosure: vi.fn(), getIllPeople: vi.fn(), getIllConnections: vi.fn(), getIllSystems: vi.fn(),
  getIllConnection: vi.fn(), createIllConnection: vi.fn(), updateIllConnection: vi.fn(), removeIllConnection: vi.fn(),
  lookAtIllTitle: vi.fn(), getIllCatalogs: vi.fn(), copyIllCatalog: vi.fn(), uploadIllCatalog: vi.fn(),
  exportIllDirectory: vi.fn(), loadIllDirectory: vi.fn(),
}));

vi.mock('../../lib/api/illRequests', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/illRequests')>()),
  getIllPreferences: vi.fn(), setIllPreferences: vi.fn(),
}));

vi.mock('../../lib/saveFile', () => ({ saveFile: vi.fn() }));

const ill = vi.mocked(illApi);
const requests = vi.mocked(requestsApi);
const grant = (...keys: string[]) => vi.mocked(usePermissionsHook.usePermissions).mockReturnValue({
  hasPermission: (k: string) => keys.includes(k),
} as never);

const holding = (library: string, extra: Partial<IllHolding> = {}): IllHolding => ({
  library_id: library, library, code: library, connection_id: 'c', record_id: '1', call_number: '813 A', location: null,
  copies: 1, available: 1, status: 'available', due: null, checked: true, as_of: null, ...extra,
});
const title = (name: string, holdings: IllHolding[], extra: Partial<IllTitle> = {}): IllTitle => ({
  key: name, title: name, subtitle: null, author: 'Austen, Jane', format: 'book', format_label: 'Book', year: 1999,
  first_year: 1999, edition: null, publisher: null, language: null, isbns: ['9780000000001'], lccn: null, oclc: null,
  summary: null, subjects: ['England'], holdings, libraries: holdings.length, available_at: 1, ...extra,
});
const catalog = (name: string, state: 'searching' | 'found' | 'failed', extra = {}) =>
  ({ connection_id: name, name, shared: false, state, found: 1, shown: 1, message: null, ...extra });

const LIBRARY: IllLibrary = {
  library_id: 'l1', name: 'Maple Library', code: 'MAPLE', kind: 'public', city: 'Mapleton', state: null, lends: true,
  borrows: true, is_active: true, closed_until: null, searched: true, contact_name: 'Ines', email: 'ines@example.org',
  phone: null, courier_stop: 'R2', connector_instance_id: 'c1', connection_name: 'Maple Koha', branch_codes: ['MAPLE'],
  website: null, street: '1 Main St', postal_code: '00000', delivery_note: null, hours: { mon: '9–5' }, lending_policy: null,
  loan_days: 28, formats_not_lent: ['dvd'], notify: 'each', closures: [], staff: [], admin_note: null, may_edit: true, may_manage: true,
  max_renewals: null, renewal_days: null, lend_at_once: null, reader_limit: null, reader_requests: null, email_readers: null, checks_cards: false, outside: false, system_id: null, system_name: null, symbol: null,
  created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z',
};

function Where() {
  const { pathname, search } = useLocation();
  return <output data-testid="where">{pathname + search}</output>;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const base = '/organizations/:orgId/library/ill';
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/organizations/org/library/ill${path}`]}>
        <Routes>
          <Route path={`${base}/search`} element={<IllSearchPage />} />
          <Route path={`${base}/connections`} element={<IllConnectionsPage />} />
          <Route path={`${base}/connections/new/library`} element={<IllConnectionPage type="library-system" />} />
          <Route path={`${base}/connections/new/system`} element={<IllConnectionPage type="ill-system" />} />
          <Route path={`${base}/connections/:connectionId`} element={<IllConnectionPage />} />
          <Route path={`${base}/libraries`} element={<IllLibrariesPage />} />
          <Route path={`${base}/libraries/spreadsheet`} element={<IllSpreadsheetPage />} />
          <Route path={`${base}/libraries/new`} element={<IllLibraryPage />} />
          <Route path={`${base}/libraries/:libraryId`} element={<IllLibraryPage />} />
        </Routes>
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('ill.view', 'ill.manage');
  ill.getIllMe.mockResolvedValue({ everything: true, libraries: [], in_use: true });
  ill.getIllLibraries.mockResolvedValue({ items: [LIBRARY], closures: [] });
  ill.getIllLibrary.mockResolvedValue(LIBRARY);
  requests.getIllPreferences.mockResolvedValue({ preferred: [], blocked: [], may_edit: true });
  ill.getIllSystems.mockResolvedValue({ items: [] });
  ill.getIllConnections.mockResolvedValue({ items: [
    { connector_instance_id: 'c1', name: 'Maple Koha', system: 'koha', system_label: 'Koha', is_active: true, libraries: [] },
  ] });
});

describe('searching libraries', () => {
  let hear: (r: IllResults) => void;
  let finish: () => void;
  let fail: (e: Error) => void;
  beforeEach(() => {
    ill.searchIll.mockImplementation((_org, _q, onResults) => new Promise<void>((resolve, reject) => {
      hear = onResults;
      finish = resolve;
      fail = reject;
    }));
  });
  const EMMA = title('Emma', [holding('Maple'), holding('Oak', { status: 'out', available: 0, due: '2026-12-24' })]);
  const FILM = title('Emma, the film', [holding('Oak')], { format: 'dvd', format_label: 'DVD', author: null });

  it('asks for something to look for, then looks', async () => {
    renderAt('/search');
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Type something');
    fireEvent.change(screen.getByLabelText('Title, author, subject or ISBN'), { target: { value: ' emma ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(screen.getByTestId('where')).toHaveTextContent('/search?q=emma');
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalledTimes(1));
    expect(ill.searchIll.mock.calls[0][1]).toMatchObject({ q: 'emma', title: '' });
  });

  it('shows what has been found as libraries answer, and who didn’t', async () => {
    const { container } = renderAt('/search?q=emma');
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalled());
    act(() => hear({ titles: [EMMA], total: 1, searching: 1, more: false, done: false, catalogs: [catalog('Maple', 'found'), catalog('Oak', 'searching')] }));
    expect(await screen.findByRole('heading', { name: 'Emma' })).toBeInTheDocument();
    expect(screen.getByText(/1 of 2 catalogs have answered/)).toBeInTheDocument();
    act(() => hear({
      titles: [EMMA, FILM], total: 2, searching: 0, more: false, done: true,
      catalogs: [catalog('Maple', 'found', { found: 60, shown: 25 }), catalog('Pine', 'failed', { message: 'It didn’t answer in 10 seconds' })],
    }));
    await act(async () => finish());
    expect(screen.getByRole('heading', { name: '2 titles' })).toBeInTheDocument();
    expect(screen.getByText('Found 2 titles')).toHaveAttribute('role', 'status');
    expect(screen.getByText('Pine: It didn’t answer in 10 seconds')).toBeInTheDocument();
    expect(screen.getByText(/The libraries have more than is shown/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Show 2 libraries' }));
    const rows = within(screen.getByRole('table', { name: 'Emma' })).getAllByRole('row').map((r) => r.textContent);
    expect(rows).toEqual(['LibraryWhereIs it in?', 'Maple813 AIn', expect.stringMatching(/^Oak813 AChecked out, due Dec 24/)]);
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(screen.getByRole('button', { name: 'Search again' }));
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalledTimes(2));
  });

  it('shows what is in the shared catalog at once, and checks whether it’s in', async () => {
    const unknown = { status: 'unknown' as const, available: 0, checked: false };
    const t = title('Emma', [holding('Maple', unknown), holding('Oak', unknown)]);
    renderAt('/search?q=emma');
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalled());
    act(() => hear({ titles: [t], total: 1, searching: 1, more: true, done: false, catalogs: [catalog('Maple', 'searching', { shared: true })] }));
    expect(await screen.findByText('Checking whether it’s in…')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Show 2 libraries' }));
    const table = () => within(screen.getByRole('table', { name: 'Emma' })).getAllByRole('row').slice(1).map((r) => r.textContent);
    expect(table()).toEqual(['Maple813 AChecking…', 'Oak813 AChecking…']);
    expect(ill.lookAtIllTitle).not.toHaveBeenCalled();
    // It wasn't one of those checked as they were found.
    let say = (_: { holdings: IllHolding[] }) => {};
    ill.lookAtIllTitle.mockReturnValue(new Promise((resolve) => { say = resolve; }));
    act(() => hear({
      titles: [t], total: 1, searching: 0, more: true, done: true,
      catalogs: [catalog('Maple', 'found', { shared: true }), catalog('Oak', 'failed', { shared: true, message: 'Nothing answered' })],
    }));
    await act(async () => finish());
    expect(screen.getByText('1 catalog couldn’t say which copies are in')).toBeInTheDocument();
    expect(screen.getByText(/The libraries have more than is shown/)).toBeInTheDocument();
    await waitFor(() => expect(ill.lookAtIllTitle).toHaveBeenCalledWith('/organizations/org/ill/search', 'Emma'));
    expect(screen.getByText('Checking which copies are in')).toHaveAttribute('role', 'status');
    await act(async () => say({ holdings: [holding('Maple', { status: 'out', available: 0 }), holding('Oak', unknown)] }));
    await waitFor(() => expect(table()).toEqual(['Oak813 AMay be in', 'Maple813 AChecked out']));
    expect(ill.lookAtIllTitle).toHaveBeenCalledTimes(1);
  });

  it('says when a copy was in, if its system can’t be asked', async () => {
    const as_of = '2026-12-10T15:00:00Z';
    renderAt('/search?q=emma');
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalled());
    act(() => hear({
      titles: [title('Emma', [
        holding('Maple', { as_of }), holding('Oak', { as_of, status: 'out', available: 0, due: '2026-12-24' }),
        holding('Pine', { as_of, status: 'not_lent', available: 0 }), holding('Elm'),
      ])],
      total: 1, searching: 0, more: false, done: true, catalogs: [catalog('Maple', 'found', { shared: true })],
    }));
    await act(async () => finish());
    fireEvent.click(screen.getByRole('button', { name: 'Show 4 libraries' }));
    const row = (name: string) => screen.getByRole('rowheader', { name }).closest('tr')!.textContent;
    expect(row('Maple')).toMatch(/InAs of Dec 10/);
    expect(row('Oak')).toMatch(/Checked out, due Dec 24.*As of Dec 10/);
    expect(row('Pine')).not.toContain('As of');
    expect(row('Elm')).not.toContain('As of');
    expect(ill.lookAtIllTitle).not.toHaveBeenCalled();
  });

  it('is narrowed by format, library and what is in', async () => {
    renderAt('/search?q=emma');
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalled());
    act(() => hear({ titles: [EMMA, FILM], total: 2, searching: 0, more: false, done: true, catalogs: [catalog('Maple', 'found')] }));
    await act(async () => finish());
    fireEvent.click(screen.getByLabelText('DVD (1)'));
    expect(screen.queryByRole('heading', { name: 'Emma' })).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '1 title of 2' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Show all' }));
    fireEvent.click(screen.getByLabelText('Oak (2)'));
    fireEvent.click(screen.getByLabelText('In now'));
    expect(screen.getByRole('heading', { name: '1 title of 2' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Words in the title or author'), { target: { value: 'nothing' } });
    expect(screen.getByText(/None of the titles found fit/)).toBeInTheDocument();
  });

  it('says when nothing has it, when nothing can be searched, and when it broke', async () => {
    const first = renderAt('/search?q=zzz');
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalled());
    act(() => hear({ titles: [], total: 0, searching: 0, more: false, done: true, catalogs: [catalog('Maple', 'found', { found: 0 })] }));
    await act(async () => finish());
    expect(screen.getByText(/No library that answered has it/)).toBeInTheDocument();
    first.unmount();

    const second = renderAt('/search?q=zzz');
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalledTimes(2));
    act(() => hear({ titles: [], total: 0, searching: 0, more: false, done: true, catalogs: [] }));
    expect(screen.getByText(/No library’s catalog can be searched yet/)).toBeInTheDocument();
    second.unmount();

    renderAt('/search?q=zzz');
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalledTimes(3));
    await act(async () => fail(new Error('The search stopped')));
    expect(screen.getByRole('alert')).toHaveTextContent('The search stopped');
  });
});

describe('the directory', () => {
  it('lists libraries, and finds one', async () => {
    ill.getIllMe.mockResolvedValue({ everything: false, libraries: [{ library_id: 'l1', name: 'Maple Library', code: 'MAPLE', is_manager: false }] });
    ill.getIllLibraries.mockResolvedValue({ closures: [], items: [
      LIBRARY, { ...LIBRARY, library_id: 'l2', name: 'Élan School', code: 'ELAN', kind: 'school', borrows: false, closed_until: '2026-12-20', searched: false },
    ] });
    const { container } = renderAt('/libraries');
    const table = await screen.findByRole('table', { name: 'Libraries' });
    await waitFor(() => expect(within(table).getByText('MAPLE · Public · Yours')).toBeInTheDocument());
    expect(table).toHaveTextContent('Lends onlyClosed until Dec 20, 2026Catalog not searched');
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.change(screen.getByLabelText('Find a library'), { target: { value: 'elan' } });
    expect(screen.getByText('1 of 2')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Kind'), { target: { value: 'public' } });
    expect(screen.getByText('0 of 2')).toBeInTheDocument();
  });

  it('is changed only by those who run interlibrary loan', async () => {
    grant('ill.view');
    renderAt('/libraries');
    await screen.findByRole('link', { name: 'Maple Library' });
    expect(screen.queryByRole('link', { name: 'Add a library' })).not.toBeInTheDocument();
    expect(screen.queryByText('When every library is closed')).not.toBeInTheDocument();
  });

  it('closes every library for some days', async () => {
    ill.addIllClosure.mockResolvedValue({} as never);
    renderAt('/libraries');
    fireEvent.click(await screen.findByRole('button', { name: 'Add days' }));
    expect(screen.getByLabelText('First day')).toHaveFocus();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Give the first day');
    fireEvent.change(screen.getByLabelText('First day'), { target: { value: '2026-12-24' } });
    fireEvent.change(screen.getByLabelText('Why (optional)'), { target: { value: 'Holiday' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(ill.addIllClosure).toHaveBeenCalledWith('org', null, { starts_on: '2026-12-24', ends_on: null, reason: 'Holiday' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Add days' })).toHaveFocus());
  });
});

describe('a library', () => {
  it('shows its entry', async () => {
    const { container } = renderAt('/libraries/l1');
    expect(await screen.findByRole('heading', { name: 'Maple Library', level: 1 })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Lending and borrowing' })).toHaveTextContent('Lends for28 daysDoesn’t lendDVD');
    expect(screen.getByRole('region', { name: 'Catalog' })).toHaveTextContent('Maple Koha');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('is changed, and says why when it isn’t', async () => {
    ill.updateIllLibrary.mockRejectedValueOnce(new ApiError('That code is taken', 409)).mockResolvedValue({ ...LIBRARY, name: 'Maple Free Library' });
    const { container } = renderAt('/libraries/l1');
    fireEvent.click(await screen.findByRole('button', { name: 'Change' }));
    const form = screen.getByRole('form', { name: 'Maple Library' });
    await within(form).findByRole('option', { name: 'Maple Koha (Koha)' });
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.change(within(form).getByLabelText('Code'), { target: { value: '' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    expect(within(form).getByRole('alert')).toHaveTextContent('Give the library’s name and its code');
    fireEvent.change(within(form).getByLabelText('Code'), { target: { value: 'MFL' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(within(form).getByRole('alert')).toHaveTextContent('That code is taken'));
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('heading', { name: 'Maple Free Library' })).toBeInTheDocument();
    expect(ill.updateIllLibrary).toHaveBeenLastCalledWith('org', 'l1', expect.objectContaining({ code: 'MFL', connector_instance_id: 'c1' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Change' })).toHaveFocus());
  });

  it('says what its readers can do, or leaves it to the group', async () => {
    ill.updateIllLibrary.mockResolvedValue(LIBRARY);
    renderAt('/libraries/l1');
    fireEvent.click(await screen.findByRole('button', { name: 'Change' }));
    expect(screen.getByLabelText('May they ask for things themselves?')).toHaveAccessibleDescription(/doesn’t check their cards/);
    fireEvent.change(screen.getByLabelText('May they ask for things themselves?'), { target: { value: 'off' } });
    fireEvent.change(screen.getByLabelText('Are they emailed about what they asked for?'), { target: { value: 'no' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(ill.updateIllLibrary).toHaveBeenLastCalledWith(
      'org', 'l1', expect.objectContaining({ reader_requests: 'off', email_readers: false })));
    fireEvent.click(await screen.findByRole('button', { name: 'Change' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(ill.updateIllLibrary).toHaveBeenLastCalledWith(
      'org', 'l1', expect.objectContaining({ reader_requests: null, email_readers: null })));
  });

  it('leaves its own manager the library’s part of its entry', async () => {
    ill.getIllLibrary.mockResolvedValue({ ...LIBRARY, may_manage: false, staff: [{ user_id: 'u1', name: 'Jo', email: 'jo@example.org', is_manager: true }] });
    renderAt('/libraries/l1');
    expect(await screen.findByRole('region', { name: 'Staff' })).toHaveTextContent('Jo jo@example.orgManager');
    expect(screen.queryByRole('button', { name: 'Add someone' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Change' }));
    expect(screen.queryByLabelText('Code')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Lending policy')).toBeInTheDocument();
  });

  it('has staff', async () => {
    const jo = { user_id: 'u1', name: 'Jo', email: 'jo@example.org' };
    ill.getIllPeople.mockResolvedValue({ items: [jo] });
    ill.setIllStaff.mockImplementation((_o, _l, staff) => Promise.resolve({ ...LIBRARY, staff: staff.map((s) => ({ ...jo, ...s })) }));
    renderAt('/libraries/l1');
    fireEvent.click(await screen.findByRole('button', { name: 'Add someone' }));
    fireEvent.change(screen.getByLabelText('Name or email'), { target: { value: 'jo' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Add Jo' }));
    await waitFor(() => expect(ill.setIllStaff).toHaveBeenLastCalledWith('org', 'l1', [{ user_id: 'u1', is_manager: false }]));
    fireEvent.click(await screen.findByLabelText('Manager'));
    await waitFor(() => expect(ill.setIllStaff).toHaveBeenLastCalledWith('org', 'l1', [{ user_id: 'u1', is_manager: true }]));
    fireEvent.click(screen.getByRole('button', { name: 'Remove Jo' }));
    await waitFor(() => expect(ill.setIllStaff).toHaveBeenLastCalledWith('org', 'l1', []));
  });

  it('is added, and deleted', async () => {
    ill.addIllLibrary.mockResolvedValue(LIBRARY);
    ill.deleteIllLibrary.mockResolvedValue({});
    renderAt('/libraries/new');
    const form = screen.getByRole('form', { name: 'New library' });
    fireEvent.change(within(form).getAllByLabelText('Name')[0], { target: { value: 'Maple Library' } });
    fireEvent.change(within(form).getByLabelText('Code'), { target: { value: 'MAPLE' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/ill/libraries/l1'));
    fireEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(ill.deleteIllLibrary).toHaveBeenCalledWith('org', 'l1'));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(/\/ill\/libraries$/));
  });
});

describe('a library outside the group', () => {
  const FAR: IllLibrary = { ...LIBRARY, library_id: 'l9', name: 'Far University', code: 'FAR', kind: 'academic', outside: true,
    searched: false, connector_instance_id: null, connection_name: null, branch_codes: [], system_id: 's1', system_name: 'WorldShare', symbol: 'OCLC:FAR' };
  beforeEach(() => {
    ill.getIllSystems.mockResolvedValue({ items: [
      { connector_instance_id: 's1', name: 'WorldShare', kind: 'openurl', is_active: true, libraries: ['Far University'], address: null, waiting: 0, failed: 0 },
      { connector_instance_id: 's2', name: 'ReShare', kind: 'iso18626', is_active: false, libraries: [], address: 'https://x', waiting: 0, failed: 0 },
    ] });
  });

  it('is marked in the directory', async () => {
    ill.getIllLibraries.mockResolvedValue({ items: [LIBRARY, FAR, { ...FAR, library_id: 'l8', name: 'Old', is_active: false }], closures: [] });
    renderAt('/libraries');
    const [, maple, far, old] = within(await screen.findByRole('table', { name: 'Libraries' })).getAllByRole('row');
    expect(maple).not.toHaveTextContent('Outside the group');
    expect(far).toHaveTextContent('Lends and borrowsOutside the group');
    expect(far).not.toHaveTextContent('Catalog not searched');
    expect(old).toHaveTextContent('Not in use now');
  });

  it('is added, with what it is reached through', async () => {
    ill.addIllLibrary.mockResolvedValue(FAR);
    ill.getIllLibrary.mockResolvedValue(FAR);
    const { container } = renderAt('/libraries/new');
    fireEvent.change(screen.getAllByLabelText('Name')[0], { target: { value: 'Far University' } });
    fireEvent.change(screen.getByLabelText('Code'), { target: { value: 'FAR' } });
    expect(ill.getIllSystems).not.toHaveBeenCalled();
    fireEvent.click(screen.getByLabelText('Outside the group'));
    expect(screen.queryByLabelText('Catalog')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Email it about its requests')).not.toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Its readers' })).not.toBeInTheDocument();
    await screen.findByRole('option', { name: 'ReShare (ISO 18626, turned off)' });
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.change(screen.getByLabelText('Reached through'), { target: { value: 's1' } });
    fireEvent.change(screen.getByLabelText('Symbol'), { target: { value: ' OCLC:FAR ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(ill.addIllLibrary).toHaveBeenCalledWith('org', expect.objectContaining({
      outside: true, system_id: 's1', symbol: 'OCLC:FAR', connector_instance_id: null, branch_codes: [],
    })));
    // It has nobody here, and asks for nothing here.
    const reached = await screen.findByRole('region', { name: 'How it’s reached' });
    expect(within(reached).getByRole('link', { name: 'WorldShare' })).toHaveAttribute('href', '/organizations/org/library/ill/connections/s1');
    expect(reached).toHaveTextContent('SymbolOCLC:FAR');
    expect(screen.queryByRole('region', { name: 'Staff' })).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Whom it borrows from' })).not.toBeInTheDocument();
  });

  it('joins the group', async () => {
    ill.getIllLibrary.mockResolvedValue(FAR);
    ill.updateIllLibrary.mockResolvedValue({ ...FAR, outside: false, system_id: null });
    renderAt('/libraries/l9');
    fireEvent.click(await screen.findByRole('button', { name: 'Change' }));
    fireEvent.click(screen.getByLabelText('Outside the group'));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(ill.updateIllLibrary).toHaveBeenCalledWith('org', 'l9', expect.objectContaining({ outside: false, system_id: null })));
  });

  it('may be asked by hand', async () => {
    ill.getIllLibrary.mockResolvedValue({ ...FAR, system_id: null, system_name: null });
    renderAt('/libraries/l9');
    expect(await screen.findByRole('region', { name: 'How it’s reached' })).toHaveTextContent('Nothing: it’s asked by hand');
  });
});

describe('the catalogs', () => {
  const CATALOG: IllCatalog = {
    connector_instance_id: 'c1', name: 'Maple Koha', system_label: 'Koha', is_active: true, libraries: ['Maple Library'],
    divided: false, asked: true, harvest: 'oai', status: 'done', message: null, read: 0, records: 12000, without_copies: 0, shared: true,
    finished_at: '2026-12-01T06:00:00Z', succeeded_at: '2026-12-01T06:00:00Z', next_at: '2099-12-02T06:00:00Z', files: [],
    works: true, check_message: null, checked_at: '2026-12-01T06:00:00Z',
  };
  const catalogs = (...items: Partial<IllCatalog>[]) => ill.getIllCatalogs.mockResolvedValue({
    items: items.map((x, i) => ({ ...CATALOG, connector_instance_id: `c${i}`, ...x })),
  });
  const row = (name: string) => screen.getByRole('rowheader', { name: new RegExp(`^${name}`) }).closest('tr')!;

  it('say which are copied, and which have a problem', async () => {
    catalogs(
      {},
      { name: 'Oak', harvest: 'none', status: 'off', shared: false, records: 0, works: false, check_message: 'Nothing answered', libraries: [] },
      { name: 'Elm', status: 'failed', message: 'It took too long to answer', libraries: ['A', 'B', 'C', 'D'], divided: true, without_copies: 2 },
      { name: 'Pine', is_active: false, works: false },
      { name: 'Ash', status: 'running', read: 500, shared: false, works: null },
      { name: 'Fir', harvest: 'upload', status: 'off', shared: false },
      { name: 'Yew', status: 'waiting', next_at: '2020-01-01T00:00:00Z' },
      { name: 'Ivy', asked: false, harvest: 'upload', works: null },
    );
    const { container } = renderAt('/connections');
    await screen.findByRole('table', { name: 'Catalogs' });
    expect(screen.getByText(/^4 of 8 catalogs are copied into the shared catalog, with 48,000 titles\. 2 have a problem\.$/)).toBeInTheDocument();
    expect(row('Maple Koha')).toHaveTextContent('WorksTried Dec 1, 2026');
    expect(row('Maple Koha')).toHaveTextContent('12,000 titles');
    expect(row('Oak')).toHaveTextContent('Doesn’t workNothing answered');
    expect(row('Oak')).toHaveTextContent('No library uses it');
    expect(within(row('Oak')).queryByRole('button')).not.toBeInTheDocument();
    expect(row('Elm')).toHaveTextContent('4 libraries');
    expect(row('Elm')).toHaveTextContent('It took too long to answer');
    expect(row('Elm')).toHaveTextContent('2 titles can’t be found: their records don’t say which library has them.');
    expect(row('Pine')).toHaveTextContent('Turned off');
    expect(row('Ash')).toHaveTextContent('Not tried yetBeing copied now: 500 records so far');
    expect(row('Fir')).toHaveTextContent('No file uploaded yet');
    expect(row('Yew')).toHaveTextContent('To be copied in the next few minutes');
    expect(row('Ivy')).toHaveTextContent('Not asked: what’s copied from it is searched');
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(screen.getByLabelText('Only those with a problem'));
    expect(screen.getAllByRole('row')).toHaveLength(3);
    fireEvent.change(screen.getByLabelText('Find a catalog'), { target: { value: 'zzz' } });
    expect(screen.getByText('None fit.')).toBeInTheDocument();
  });

  it('can be copied now', async () => {
    catalogs({});
    renderAt('/connections');
    const copy = await screen.findByRole('button', { name: 'Copy now' });
    expect(copy).toHaveAccessibleDescription('Maple Koha');
    ill.copyIllCatalog.mockRejectedValueOnce(new ApiError('This connection is off. Turn it on first', 409));
    fireEvent.click(copy);
    expect(await screen.findByRole('alert')).toHaveTextContent('Maple Koha: This connection is off');
    ill.copyIllCatalog.mockResolvedValue({ ...CATALOG, connector_instance_id: 'c0', status: 'waiting', next_at: '2020-01-01T00:00:00Z' });
    fireEvent.click(copy);
    expect(await screen.findByText('Maple Koha will be copied in the next few minutes.')).toHaveAttribute('role', 'status');
    expect(ill.copyIllCatalog).toHaveBeenLastCalledWith('org', 'c0');
    await waitFor(() => expect(copy).toHaveAttribute('aria-disabled', 'true'));
    fireEvent.click(copy);
    expect(ill.copyIllCatalog).toHaveBeenCalledTimes(2);
  });

  it('can be uploaded', async () => {
    catalogs({ harvest: 'upload', status: 'off', shared: false });
    const { container } = renderAt('/connections');
    fireEvent.click(await screen.findByRole('button', { name: 'Upload' }));
    const form = within(screen.getByRole('form', { name: 'Upload Maple Koha' }));
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(form.getByRole('button', { name: 'Upload' }));
    expect(form.getByRole('alert')).toHaveTextContent('Choose a file.');
    const choose = (file: File) => fireEvent.change(form.getByLabelText('File of records'), { target: { files: [file] } });
    const big = new File(['x'], 'all.mrc');
    Object.defineProperty(big, 'size', { value: 31 * 1024 * 1024 });
    choose(big);
    fireEvent.click(form.getByRole('button', { name: 'Upload' }));
    expect(form.getByRole('alert')).toHaveTextContent('larger than 30 MB');
    const file = new File(['x'], 'part.mrc');
    choose(file);
    fireEvent.click(form.getByLabelText('Part of it'));
    ill.uploadIllCatalog.mockRejectedValueOnce(new ApiError('The file isn’t MARC records', 422))
      .mockResolvedValue({ ...CATALOG, connector_instance_id: 'c0', harvest: 'upload', status: 'waiting', files: ['part.mrc'], shared: false });
    fireEvent.click(form.getByRole('button', { name: 'Upload' }));
    expect(await form.findByRole('alert')).toHaveTextContent('isn’t MARC records');
    fireEvent.click(form.getByRole('button', { name: 'Upload' }));
    expect(await form.findByText(/^part.mrc is uploaded/)).toBeInTheDocument();
    expect(ill.uploadIllCatalog).toHaveBeenLastCalledWith('org', 'c0', file, false);
    expect(row('Maple Koha')).toHaveTextContent('Waiting to be read: part.mrc');
  });

  it('are for those who run interlibrary loan', () => {
    grant('ill.view');
    renderAt('/connections');
    expect(screen.getByText(/takes the permission to run interlibrary loan/)).toBeInTheDocument();
    expect(ill.getIllCatalogs).not.toHaveBeenCalled();
  });
});

describe('the other loan systems', () => {
  const SYSTEM = { connector_instance_id: 's1', name: 'WorldShare', kind: 'iso18626', is_active: true, libraries: ['Far College'], address: null, waiting: 0, failed: 0 } as const;
  beforeEach(() => ill.getIllCatalogs.mockResolvedValue({ items: [] }));

  it('say what each is for, and what hasn’t reached it', async () => {
    ill.getIllSystems.mockResolvedValue({ items: [
      { ...SYSTEM }, { ...SYSTEM, connector_instance_id: 's2', name: 'Stuck', failed: 1, waiting: 2, libraries: [] },
      { ...SYSTEM, connector_instance_id: 's3', name: 'Off', is_active: false, failed: 3 },
    ] as never });
    const { container } = renderAt('/connections');
    await screen.findByRole('table', { name: 'Other loan systems' });
    const row = (name: string) => screen.getByRole('link', { name }).closest('tr')!;
    expect(screen.getByRole('link', { name: 'WorldShare' })).toHaveAttribute('href', '/organizations/org/library/ill/connections/s1');
    expect(row('WorldShare')).toHaveTextContent('Far CollegeNothing waiting');
    expect(row('Stuck')).toHaveTextContent('No library uses it1 message couldn’t be sent2 messages waiting to be sent');
    expect(row('Off')).toHaveTextContent('Turned off');
    expect(screen.getByText('No library system is connected yet.')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('can be connected, as can libraries', async () => {
    ill.getIllSystems.mockResolvedValue({ items: [] });
    renderAt('/connections');
    expect(await screen.findByText('None is connected.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Connect a library' })).toHaveAttribute('href', '/organizations/org/library/ill/connections/new/library');
    fireEvent.click(screen.getByRole('link', { name: 'Connect a loan system' }));
    expect(await screen.findByRole('heading', { name: 'Connect a loan system', level: 1 })).toBeInTheDocument();
  });
});

describe('a connection', () => {
  const at = '/organizations/org/library/ill/connections';
  const KOHA: IllSavedConnection = {
    connector_instance_id: 'c1', type: 'library-system', name: 'Maple Koha', is_active: true,
    config: { system: 'koha', host: 'maple.example.org', port: 210, database: 'biblios', copies: 'koha' },
  };
  const OTHER: IllSavedConnection = {
    connector_instance_id: 's1', type: 'ill-system', name: 'WorldShare', is_active: true,
    config: { kind: 'iso18626', url: 'https://far.example.org/iso18626', symbol: 'ISIL:US-GRP' },
  };
  const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
  const name = async (value: string) => fireEvent.change(await screen.findByLabelText('Name'), { target: { value } });
  beforeEach(() => {
    ill.getIllCatalogs.mockResolvedValue({ items: [] });
    ill.getIllSystems.mockResolvedValue({ items: [] });
  });

  it('is made, for a library', async () => {
    ill.createIllConnection.mockResolvedValue(KOHA);
    const { container } = renderAt('/connections/new/library');
    expect(await screen.findByRole('heading', { name: 'Connect a library', level: 1 })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    await name('Maple Koha');
    press('Save');
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(new RegExp(`^${at}$`)));
    expect(ill.createIllConnection).toHaveBeenCalledWith('org', expect.objectContaining({ type: 'library-system', name: 'Maple Koha' }));
  });

  it('is made, for a loan system, and goes on to the address to give out', async () => {
    ill.createIllConnection.mockResolvedValue(OTHER);
    ill.getIllConnection.mockResolvedValue(OTHER);
    renderAt('/connections/new/system');
    await name('WorldShare');
    press('Save');
    expect(await screen.findByRole('heading', { name: 'WorldShare', level: 1 })).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent(`${at}/s1`);
  });

  it('isn’t made, if it’s not wanted', async () => {
    renderAt('/connections/new/system');
    await screen.findByLabelText('Name');
    press('Cancel');
    expect(await screen.findByRole('heading', { name: 'Connections', level: 1 })).toBeInTheDocument();
    expect(ill.createIllConnection).not.toHaveBeenCalled();
  });

  it('is changed', async () => {
    ill.getIllConnection.mockResolvedValue(KOHA);
    ill.updateIllConnection.mockResolvedValue({ ...KOHA, name: 'Maple' });
    const { container } = renderAt('/connections/c1');
    await screen.findByRole('heading', { name: 'Maple Koha', level: 1 });
    expect((await checkA11y(container)).violations).toEqual([]);
    await name('Maple');
    press('Save');
    expect(await screen.findByText('Saved')).toHaveAttribute('role', 'status');
    expect(screen.getByRole('heading', { name: 'Maple', level: 1 })).toBeInTheDocument();
    expect(ill.updateIllConnection).toHaveBeenCalledWith('org', 'c1', expect.objectContaining({ name: 'Maple', is_active: true }));
  });

  it('is removed, once that’s confirmed', async () => {
    ill.getIllConnection.mockResolvedValue(OTHER);
    ill.removeIllConnection.mockRejectedValueOnce(new ApiError('Loans have been passed to it. Turn it off instead', 409)).mockResolvedValue(undefined as never);
    renderAt('/connections/s1');
    await screen.findByRole('heading', { name: 'WorldShare', level: 1 });
    const remove = () => {
      press('Remove');
      const dialog = screen.getByRole('dialog', { name: 'Remove WorldShare?' });
      expect(dialog).toHaveTextContent('asked by hand');
      fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    };
    remove();
    expect(await screen.findByRole('alert')).toHaveTextContent('Turn it off instead');
    remove();
    expect(await screen.findByRole('heading', { name: 'Connections', level: 1 })).toBeInTheDocument();
    expect(ill.removeIllConnection).toHaveBeenLastCalledWith('org', 's1');
  });

  it('may not be there', async () => {
    ill.getIllConnection.mockRejectedValue(new ApiError('Connection not found', 404));
    renderAt('/connections/c9');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'All connections' })).toHaveAttribute('href', at);
  });

  it('is for those who run interlibrary loan', () => {
    grant('ill.view');
    renderAt('/connections/c1');
    expect(screen.getByText(/takes the permission to run interlibrary loan/)).toBeInTheDocument();
    expect(ill.getIllConnection).not.toHaveBeenCalled();
  });
});

describe('a spreadsheet of libraries', () => {
  const LOAD: IllDirectoryLoad = { dry_run: true, add: 1, change: 1, same: 3, problems: [], ignored: [], strangers: [], rows: [
    { line: 2, code: 'ELM', name: 'Elm Library', what: 'add', changes: [] },
    { line: 3, code: 'MAPLE', name: 'Maple Library', what: 'change', changes: [{ column: 'City', before: '', after: 'Mapleton' }] },
  ] };
  const choose = (name = 'libraries.csv', size?: number) => {
    const file = new File(['Code'], name);
    if (size) Object.defineProperty(file, 'size', { value: size });
    fireEvent.change(screen.getByLabelText('Spreadsheet'), { target: { files: [file] } });
    return file;
  };
  const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
  beforeEach(() => {
    grant('ill.view', 'ill.manage');
    ill.loadIllDirectory.mockReset();
    ill.exportIllDirectory.mockReset();
  });

  it('is reached from the directory', async () => {
    ill.getIllLibraries.mockResolvedValue({ items: [LIBRARY], closures: [] });
    renderAt('/libraries');
    fireEvent.click(await screen.findByRole('link', { name: 'Use a spreadsheet' }));
    expect(screen.getByRole('heading', { name: 'Libraries in a spreadsheet', level: 1 })).toBeInTheDocument();
  });

  it('is downloaded', async () => {
    const blob = new Blob(['x']);
    ill.exportIllDirectory.mockRejectedValueOnce(new ApiError('Not just now', 500)).mockResolvedValue({ blob, filename: 'libraries.csv' });
    const { container } = renderAt('/libraries/spreadsheet');
    expect((await checkA11y(container)).violations).toEqual([]);
    press('Download the libraries');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    press('Download the libraries');
    await waitFor(() => expect(saveFile).toHaveBeenCalledWith(blob, 'libraries.csv'));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('is checked, then loaded', async () => {
    ill.loadIllDirectory.mockResolvedValueOnce({ ...LOAD, ignored: ['Cat'], strangers: ['a@example.org', 'b@example.org'] })
      .mockResolvedValue({ ...LOAD, dry_run: false });
    const { container } = renderAt('/libraries/spreadsheet');
    press('Check the file');
    expect(screen.getByRole('alert')).toHaveTextContent('Choose a file.');
    choose('big.csv', 3 * 1024 * 1024);
    press('Check the file');
    expect(screen.getByRole('alert')).toHaveTextContent('larger than 2 MB');
    const file = choose();
    press('Check the file');
    expect(await screen.findByText('If it’s loaded: 1 library added, 1 changed, 3 the same.')).toBeInTheDocument();
    expect(ill.loadIllDirectory).toHaveBeenLastCalledWith('org', file, true);
    expect(screen.getByRole('table', { name: 'What changes' })).toHaveTextContent('Elm LibraryELMAddedMaple LibraryMAPLECity: nothing → Mapleton');
    expect(screen.getByText(/These people aren’t in the organization.*a@example.org, b@example.org/)).toBeInTheDocument();
    expect(screen.getByText('This column isn’t read: Cat')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    screen.getByRole('button', { name: 'Load it' }).focus();
    press('Load it');
    await waitFor(() => expect(screen.getByText('Loaded: 1 library added, 1 changed, 3 the same.')).toHaveFocus());
    expect(ill.loadIllDirectory).toHaveBeenLastCalledWith('org', file, false);
    expect(screen.queryByRole('button', { name: 'Load it' })).not.toBeInTheDocument();
    press('Check the file');
    expect(screen.getByRole('alert')).toHaveTextContent('Choose a file.');
  });

  it('isn’t loaded if it’s wrong, or has nothing new', async () => {
    ill.loadIllDirectory.mockResolvedValueOnce({ ...LOAD, problems: [{ line: 3, code: 'MAPLE', message: 'Lends: “maybe” should be Yes or No' }, { line: 4, code: null, message: 'There’s no code' }] });
    const { container } = renderAt('/libraries/spreadsheet');
    choose();
    press('Check the file');
    expect(await screen.findByRole('alert')).toHaveTextContent('2 things in it are wrong. Put them right');
    expect(screen.getByRole('table', { name: 'What’s wrong' })).toHaveTextContent('3MAPLELends: “maybe” should be Yes or No4—There’s no code');
    expect(screen.queryByRole('button', { name: 'Load it' })).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    ill.loadIllDirectory.mockResolvedValueOnce({ ...LOAD, add: 0, change: 0, rows: [] });
    choose();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    press('Check the file');
    expect(await screen.findByText('Nothing to load: 3 libraries the same.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load it' })).not.toBeInTheDocument();
    ill.loadIllDirectory.mockRejectedValueOnce(new ApiError('The file has no Code column', 422));
    choose();
    press('Check the file');
    expect(await screen.findByRole('alert')).toHaveTextContent('no Code column');
  });

  it('is for those who run interlibrary loan', () => {
    grant('ill.view');
    renderAt('/libraries/spreadsheet');
    expect(screen.getByText(/takes the permission/)).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});
