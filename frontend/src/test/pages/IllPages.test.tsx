import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within, act } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import IllSearchPage from '../../pages/bridge/ill/IllSearchPage';
import IllLibrariesPage from '../../pages/bridge/ill/IllLibrariesPage';
import IllLibraryPage from '../../pages/bridge/ill/IllLibraryPage';
import * as illApi from '../../lib/api/ill';
import * as requestsApi from '../../lib/api/illRequests';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { ApiError } from '../../lib/apiClient';
import { checkA11y } from '../a11y';
import type { IllHolding, IllLibrary, IllResults, IllTitle } from '../../lib/api/ill';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/ill', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/ill')>()),
  searchIll: vi.fn(), getIllMe: vi.fn(), getIllLibraries: vi.fn(), getIllLibrary: vi.fn(), addIllLibrary: vi.fn(),
  updateIllLibrary: vi.fn(), deleteIllLibrary: vi.fn(), setIllStaff: vi.fn(), addIllClosure: vi.fn(),
  removeIllClosure: vi.fn(), getIllPeople: vi.fn(), getIllConnections: vi.fn(), getIllSystems: vi.fn(),
}));

vi.mock('../../lib/api/illRequests', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/illRequests')>()),
  getIllPreferences: vi.fn(), setIllPreferences: vi.fn(),
}));

const ill = vi.mocked(illApi);
const requests = vi.mocked(requestsApi);
const grant = (...keys: string[]) => vi.mocked(usePermissionsHook.usePermissions).mockReturnValue({
  hasPermission: (k: string) => keys.includes(k),
} as never);

const holding = (library: string, extra: Partial<IllHolding> = {}): IllHolding => ({
  library_id: library, library, code: library, connection_id: 'c', record_id: '1', call_number: '813 A', location: null,
  copies: 1, available: 1, status: 'available', due: null, ...extra,
});
const title = (name: string, holdings: IllHolding[], extra: Partial<IllTitle> = {}): IllTitle => ({
  key: name, title: name, subtitle: null, author: 'Austen, Jane', format: 'book', format_label: 'Book', year: 1999,
  first_year: 1999, edition: null, publisher: null, language: null, isbns: ['9780000000001'], lccn: null, oclc: null,
  summary: null, subjects: ['England'], holdings, libraries: holdings.length, available_at: 1, ...extra,
});
const catalog = (name: string, state: 'searching' | 'found' | 'failed', extra = {}) =>
  ({ connection_id: name, name, state, found: 1, shown: 1, message: null, ...extra });

const LIBRARY: IllLibrary = {
  library_id: 'l1', name: 'Maple Library', code: 'MAPLE', kind: 'public', city: 'Mapleton', state: null, lends: true,
  borrows: true, is_active: true, closed_until: null, searched: true, contact_name: 'Ines', email: 'ines@example.org',
  phone: null, courier_stop: 'R2', connector_instance_id: 'c1', connection_name: 'Maple Koha', branch_codes: ['MAPLE'],
  website: null, street: '1 Main St', postal_code: '00000', delivery_note: null, hours: { mon: '9–5' }, lending_policy: null,
  loan_days: 28, formats_not_lent: ['dvd'], notify: 'each', closures: [], staff: [], admin_note: null, may_edit: true, may_manage: true,
  reader_requests: null, email_readers: null, checks_cards: false, outside: false, system_id: null, system_name: null, symbol: null,
  created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z',
};

function Where() {
  const { pathname, search } = useLocation();
  return <output data-testid="where">{pathname + search}</output>;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const base = '/organizations/:orgId/bridge/ill';
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/organizations/org/bridge/ill${path}`]}>
        <Routes>
          <Route path={`${base}/search`} element={<IllSearchPage />} />
          <Route path={`${base}/libraries`} element={<IllLibrariesPage />} />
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
  ill.getIllMe.mockResolvedValue({ everything: true, libraries: [] });
  ill.getIllLibraries.mockResolvedValue({ items: [LIBRARY], closures: [] });
  ill.getIllLibrary.mockResolvedValue(LIBRARY);
  requests.getIllPreferences.mockResolvedValue({ preferred: [], blocked: [], may_edit: true });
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
    act(() => hear({ titles: [EMMA], total: 1, searching: 1, done: false, catalogs: [catalog('Maple', 'found'), catalog('Oak', 'searching')] }));
    expect(await screen.findByRole('heading', { name: 'Emma' })).toBeInTheDocument();
    expect(screen.getByText(/1 of 2 catalogs have answered/)).toBeInTheDocument();
    act(() => hear({
      titles: [EMMA, FILM], total: 2, searching: 0, done: true,
      catalogs: [catalog('Maple', 'found', { found: 60, shown: 25 }), catalog('Pine', 'failed', { message: 'It didn’t answer in 10 seconds' })],
    }));
    await act(async () => finish());
    expect(screen.getByRole('heading', { name: '2 titles' })).toBeInTheDocument();
    expect(screen.getByText('Found 2 titles')).toHaveAttribute('role', 'status');
    expect(screen.getByText('Pine: It didn’t answer in 10 seconds')).toBeInTheDocument();
    expect(screen.getByText(/Some libraries have more than is shown/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Show 2 libraries' }));
    const rows = within(screen.getByRole('table', { name: 'Emma' })).getAllByRole('row').map((r) => r.textContent);
    expect(rows).toEqual(['LibraryWhereIs it in?', 'Maple813 AIn', expect.stringMatching(/^Oak813 AChecked out, due Dec 24/)]);
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(screen.getByRole('button', { name: 'Search again' }));
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalledTimes(2));
  });

  it('is narrowed by format, library and what is in', async () => {
    renderAt('/search?q=emma');
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalled());
    act(() => hear({ titles: [EMMA, FILM], total: 2, searching: 0, done: true, catalogs: [catalog('Maple', 'found')] }));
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
    act(() => hear({ titles: [], total: 0, searching: 0, done: true, catalogs: [catalog('Maple', 'found', { found: 0 })] }));
    await act(async () => finish());
    expect(screen.getByText(/No library that answered has it/)).toBeInTheDocument();
    first.unmount();

    const second = renderAt('/search?q=zzz');
    await waitFor(() => expect(ill.searchIll).toHaveBeenCalledTimes(2));
    act(() => hear({ titles: [], total: 0, searching: 0, done: true, catalogs: [] }));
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
    expect(screen.getByRole('button', { name: 'Change' })).toHaveFocus();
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
    expect(within(reached).getByRole('link', { name: 'WorldShare' })).toHaveAttribute('href', '/organizations/org/bridge/setup/connectors/s1');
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
