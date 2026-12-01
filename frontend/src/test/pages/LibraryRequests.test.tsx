import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryRequestsPage from '../../pages/library/LibraryRequestsPage';
import LibraryPagingListPage from '../../pages/library/LibraryPagingListPage';
import LibraryPatronPage from '../../pages/library/LibraryPatronWorkspacePage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { LibraryPatron, LibraryRequest, LibraryRequestItem } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../hooks/useAuth', () => ({ useAuth: () => ({ hasAppAccess: () => true, user: null }) }));
// The patron page is a workspace: it tells the Guide and the page context what it shows.
vi.mock('../../contexts/AgentChatContext', () => ({
  useAgentChatContext: () => ({
    setEntityContext: vi.fn(), isOpen: false, entityContext: null, openChat: vi.fn(),
    closeChat: vi.fn(), openChatWithMessage: vi.fn(), registerDispatch: vi.fn(),
  }),
}));
vi.mock('../../contexts/PageContext', () => ({
  usePageContext: () => ({ setPageContext: vi.fn(), clearEntityContext: vi.fn(), hasProvider: true }),
}));
vi.mock('../../contexts/ToastContext', () => ({
  useToast: () => ({ showToast: vi.fn(), toasts: [], dismissToast: vi.fn() }),
}));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryRequests: vi.fn(),
    getLibraryPagingList: vi.fn(),
    createLibraryRequest: vi.fn(),
    stepLibraryRequest: vi.fn(),
    cancelLibraryRequest: vi.fn(),
    getLibraryPatron: vi.fn(),
    getLibraryTypes: vi.fn(),
    getShelvingLocations: vi.fn(),
    getLibraryPatronBlocks: vi.fn(),
    getLibraryLoans: vi.fn(),
  };
});

const lib = vi.mocked(libraryApi);
const perms = vi.mocked(usePermissionsHook.usePermissions);

function grant(keys: string[] | 'all') {
  perms.mockReturnValue({
    hasPermission: vi.fn((k: string) => keys === 'all' || keys.includes(k)),
    hasAnyPermission: vi.fn().mockReturnValue(true),
    hasAllPermissions: vi.fn().mockReturnValue(true),
  } as never);
}

const item = (title: string, extra: Partial<LibraryRequestItem> = {}): LibraryRequestItem => ({
  item_id: `i-${title}`, holding_id: 'h1', bib_record_id: `r-${title}`, title, statement_of_responsibility: null,
  barcode: `B-${title}`, copy_number: null, enumeration: null, chronology: null, call_number: null,
  location_id: 'l1', location_path: 'Main, Vault', status: 'paged', restricted: false, not_for_loan: false, ...extra,
});

const request = (id: string, status: LibraryRequest['status'], extra: Partial<LibraryRequest> = {}): LibraryRequest => ({
  request_id: id, status,
  status_label: { pending: 'To fetch', on_hold: 'At the desk', in_use: 'In use', completed: 'Finished', cancelled: 'Cancelled' }[status],
  needed_on: null, notes: null, cancel_reason: null,
  patron: { patron_id: 'p1', display_name: 'Smith, Jane', card_number: 'R-100', expires_on: null, status: 'current', blocked: false },
  item: item('Herbal'), placed_online: false, created_at: '2026-12-01T10:00:00Z', created_by: 'Desk', delivered_at: null, closed_at: null,
  closed_by: null, use_count: 0, in_use_since: null, ...extra,
});

const PENDING = request('q1', 'pending', {
  item: item('Herbal', { enumeration: 'v.2', call_number: 'QK 41', restricted: true }), needed_on: '2026-12-03', notes: 'Box 3',
});
const ON_HOLD = request('q2', 'on_hold', {
  item: item('Bestiary', { status: 'awaiting_pickup' }),
  patron: { patron_id: 'p2', display_name: 'Lund, Ben', card_number: null, expires_on: '2021-01-01', status: 'expired', blocked: true },
  use_count: 1,
});
const IN_USE = request('q3', 'in_use', {
  item: item('Psalter', { status: 'in_use' }), use_count: 1, in_use_since: '2026-12-01T14:30:00Z', placed_online: true, created_by: null,
});

const JANE: LibraryPatron = {
  patron_id: 'p1', card_number: 'R-100', family_name: 'Smith', given_names: 'Jane', display_name: 'Smith, Jane',
  email: null, category_id: null, category_name: null, registered_on: '2026-01-05', expires_on: null, status: 'current',
  blocked: false, phone: null, address: null, affiliation: null, research_topic: null, identity_checked_on: null,
  rules_accepted_on: null, notes: null, category_registration_months: null, created_at: null, updated_at: null,
};

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/requests" element={<LibraryRequestsPage />} />
          <Route path="/organizations/:orgId/library/requests/paging" element={<LibraryPagingListPage />} />
          <Route path="/organizations/:orgId/library/patrons/:patronId" element={<LibraryPatronPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryRequests.mockImplementation(async (_org, params) => {
    const all = [PENDING, ON_HOLD, IN_USE];
    const status = params?.status;
    const items = status === 'open' || !status ? all : all.filter((r) => r.status === status);
    return { items: params?.limit === 1 ? items.slice(0, 1) : items, total: items.length, limit: params?.limit ?? 25, offset: 0 };
  });
  lib.getLibraryPatron.mockResolvedValue(JANE);
  lib.getLibraryPatronBlocks.mockResolvedValue({ items: [] });
  lib.getLibraryLoans.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 });
  lib.getLibraryTypes.mockResolvedValue({ items: [], total: 0 });
  lib.getShelvingLocations.mockResolvedValue({
    items: [{ location_id: 'l1', path: 'Main, Vault' }, { location_id: 'l2', path: 'Annex' }] as never, total: 2,
  });
});

describe('LibraryRequestsPage', () => {
  it('shows the desk: each request, its copy, patron, status and next steps', async () => {
    const { container } = renderAt('/organizations/org-1/library/requests');
    const table = await screen.findByRole('table');
    expect(await screen.findByText('1 to fetch · 1 at the desk · 1 in use')).toBeInTheDocument();
    const herbal = within(table).getByRole('rowheader', { name: /Herbal, v\.2/ });
    expect(within(herbal).getByRole('link', { name: 'Herbal, v.2' })).toHaveAttribute('href', '/organizations/org-1/library/r-Herbal');
    expect(herbal).toHaveTextContent('QK 41 · Main, Vault · Barcode B-Herbal');
    expect(herbal).toHaveTextContent('Restricted: seen only with permission');
    expect(herbal).toHaveTextContent('Box 3');
    const row = herbal.closest('tr')!;
    expect(within(row).getByRole('link', { name: 'Smith, Jane' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/p1');
    expect(within(row).getAllByRole('cell')[1]).toHaveTextContent(/To fetch.*Needed/);
    expect(within(row).getAllByRole('button').map((b) => b.textContent)).toEqual(['At the desk', 'Hand out', 'Cancel']);

    const bestiary = within(table).getByRole('rowheader', { name: /Bestiary/ }).closest('tr')!;
    expect(bestiary).toHaveTextContent('Registration ended');
    expect(bestiary).toHaveTextContent('Blocked: can\'t be handed anything');
    expect(row).not.toHaveTextContent('Blocked');
    expect(bestiary).toHaveTextContent('Handed out 1 time');
    expect(within(bestiary).getAllByRole('button').map((b) => b.textContent)).toEqual(['Hand out', 'Back to the shelf', 'Cancel']);
    const psalter = within(table).getByRole('rowheader', { name: /Psalter/ }).closest('tr')!;
    expect(psalter).toHaveTextContent(/In useSince/);
    expect(psalter).toHaveTextContent('Requested online');
    expect(row).not.toHaveTextContent('Requested online');
    expect(within(psalter).getAllByRole('button').map((b) => b.textContent)).toEqual(['Take back', 'Back to the shelf']);
    expect(screen.getByRole('link', { name: 'Paging list' })).toHaveAttribute('href', '/organizations/org-1/library/requests/paging');
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'closed' } });
    fireEvent.change(screen.getByLabelText('Search requests'), { target: { value: ' R-100 ' } });
    await waitFor(() => expect(lib.getLibraryRequests).toHaveBeenLastCalledWith('org-1', expect.objectContaining({
      status: 'closed', q: 'R-100', offset: 0,
    })));
  });

  it('places a request from a card number and a barcode', async () => {
    lib.createLibraryRequest.mockResolvedValue(PENDING);
    renderAt('/organizations/org-1/library/requests');
    const form = await screen.findByRole('form', { name: 'Place a request' });
    fireEvent.click(within(form).getByRole('button', { name: 'Place request' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the patron’s card number.');
    expect(within(form).getByLabelText('Card number')).toHaveFocus();
    fireEvent.change(within(form).getByLabelText('Card number'), { target: { value: ' r-100 ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Place request' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the copy’s barcode.');
    fireEvent.change(within(form).getByLabelText('Barcode'), { target: { value: 'B-1' } });
    fireEvent.change(within(form).getByLabelText('Needed on (optional)'), { target: { value: '2026-12-03' } });
    fireEvent.change(within(form).getByLabelText('Notes (optional)'), { target: { value: ' Box 3 ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Place request' }));
    await waitFor(() => expect(lib.createLibraryRequest).toHaveBeenCalledWith('org-1', {
      card_number: 'r-100', barcode: 'B-1', needed_on: '2026-12-03', notes: 'Box 3',
    }));
    expect(await screen.findByText('Requested: Herbal, v.2, for Smith, Jane. It is on the paging list.')).toBeInTheDocument();
    expect(within(form).getByLabelText('Card number')).toHaveValue('');
    expect(within(form).getByLabelText('Card number')).toHaveFocus();
  });

  it('places a request for the patron chosen on their page, and says why one was refused', async () => {
    lib.createLibraryRequest.mockRejectedValue(new Error('This copy is “Missing”, so it can\'t be requested now.'));
    renderAt('/organizations/org-1/library/requests?patron=p1');
    const form = await screen.findByRole('form', { name: 'Place a request for Smith, Jane' });
    expect(within(form).queryByLabelText('Card number')).not.toBeInTheDocument();
    fireEvent.change(within(form).getByLabelText('Barcode'), { target: { value: 'B-2' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Place request' }));
    await waitFor(() => expect(lib.createLibraryRequest).toHaveBeenCalledWith('org-1', {
      patron_id: 'p1', barcode: 'B-2', needed_on: null, notes: null,
    }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('so it can\'t be requested now');
  });

  it('warns that a request for a blocked patron will be refused', async () => {
    lib.getLibraryPatron.mockResolvedValue({ ...JANE, blocked: true });
    renderAt('/organizations/org-1/library/requests?patron=p1');
    const form = await screen.findByRole('form', { name: 'Place a request for Smith, Jane' });
    expect(form).toHaveTextContent('Smith, Jane is blocked, so a request for them will be refused');
  });

  it('takes a request through a step and announces it', async () => {
    lib.stepLibraryRequest.mockResolvedValue({ ...PENDING, status: 'in_use', status_label: 'In use' });
    renderAt('/organizations/org-1/library/requests');
    fireEvent.click(await screen.findByRole('button', { name: 'Hand out: Herbal, v.2' }));
    await waitFor(() => expect(lib.stepLibraryRequest).toHaveBeenCalledWith('org-1', 'q1', 'issue'));
    expect(await screen.findByText('Handed out: Herbal, v.2, for Smith, Jane.')).toBeInTheDocument();

    lib.stepLibraryRequest.mockRejectedValue(new Error('The copy is with the researcher already.'));
    fireEvent.click(screen.getByRole('button', { name: 'Take back: Psalter' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The copy is with the researcher already.');
  });

  it('cancels a request, marking a copy that was not on the shelf missing', async () => {
    lib.cancelLibraryRequest.mockResolvedValue({ ...PENDING, status: 'cancelled', status_label: 'Cancelled' });
    renderAt('/organizations/org-1/library/requests');
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel request: Herbal, v.2' }));
    const dialog = await screen.findByRole('dialog', { name: 'Cancel this request?' });
    expect((await checkA11y(dialog)).violations).toEqual([]);
    fireEvent.change(within(dialog).getByLabelText('Reason (optional)'), { target: { value: ' Not found ' } });
    fireEvent.click(within(dialog).getByLabelText('It was not on the shelf: mark the copy missing'));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel request' }));
    await waitFor(() => expect(lib.cancelLibraryRequest).toHaveBeenCalledWith('org-1', 'q1', { reason: 'Not found', not_on_shelf: true }));
    expect(await screen.findByText('Cancelled: Herbal, v.2. The copy is marked missing.')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('offers no missing copy when the copy was already fetched, and keeps the request on second thoughts', async () => {
    renderAt('/organizations/org-1/library/requests');
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel request: Bestiary' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByLabelText(/not on the shelf/)).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Keep the request' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(lib.cancelLibraryRequest).not.toHaveBeenCalled();
  });

  it('shows requests, without patron links or steps, to someone who may only look', async () => {
    grant(['library.circulation.view']);
    renderAt('/organizations/org-1/library/requests');
    const table = await screen.findByRole('table');
    expect(screen.queryByRole('form')).not.toBeInTheDocument();
    expect(within(table).queryByRole('button')).not.toBeInTheDocument();
    expect(within(table).queryByRole('columnheader', { name: 'Next' })).not.toBeInTheDocument();
    expect(within(table).queryByRole('link', { name: 'Smith, Jane' })).not.toBeInTheDocument();
    expect(within(table).getAllByText('Smith, Jane').length).toBeGreaterThan(0);
  });

  it('says why it cannot list requests', async () => {
    lib.getLibraryRequests.mockRejectedValue(new Error('Permission denied'));
    renderAt('/organizations/org-1/library/requests');
    expect(await screen.findByText('Could not load requests: Permission denied')).toBeInTheDocument();
  });
});

describe('LibraryPagingListPage', () => {
  const print = vi.fn();
  beforeEach(() => {
    vi.stubGlobal('print', print);
    lib.getLibraryPagingList.mockResolvedValue({
      items: [
        request('a', 'pending', { item: item('Annexed', { location_path: 'Annex', call_number: 'Z 1' }) }),
        request('b', 'pending', { item: item('First shelf', { call_number: 'A 9', copy_number: '2' }), needed_on: '2026-12-01' }),
        request('c', 'pending', { item: item('Second shelf', { call_number: 'B 2' }), patron: null, notes: 'Folder 4' }),
      ],
      total: 3,
      through: '2026-12-01',
    });
  });
  afterEach(() => vi.unstubAllGlobals());

  it('lists what to fetch by location, in shelf order, and prints', async () => {
    const { container } = renderAt('/organizations/org-1/library/requests/paging');
    const annex = await screen.findByRole('region', { name: 'Annex' });
    expect(within(annex).getAllByRole('listitem')).toHaveLength(1);
    expect(annex).toHaveTextContent('Z 1Annexed');
    const vault = screen.getByRole('region', { name: 'Main, Vault' });
    const [first, second] = within(vault).getAllByRole('listitem');
    expect(first).toHaveTextContent('A 9First shelf');
    expect(first).toHaveTextContent('Barcode B-First shelf · Copy 2');
    expect(first).toHaveTextContent(/For Smith, Jane \(card R-100\), needed/);
    expect(second).toHaveTextContent('For a deleted patron');
    expect(second).toHaveTextContent('Folder 4');
    expect(screen.getByText(/3 to fetch, needed by/)).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(screen.getByRole('button', { name: 'Print' }));
    expect(print).toHaveBeenCalled();
  });

  it('narrows to a location and a day, and marks a copy at the desk', async () => {
    lib.stepLibraryRequest.mockResolvedValue(request('a', 'on_hold', { item: item('Annexed') }));
    renderAt('/organizations/org-1/library/requests/paging');
    await screen.findByRole('region', { name: 'Annex' });
    await waitFor(() => expect(within(screen.getByLabelText('Location')).getAllByRole('option')).toHaveLength(3));
    fireEvent.change(screen.getByLabelText('Location'), { target: { value: 'l2' } });
    fireEvent.change(screen.getByLabelText('Needed by'), { target: { value: '2026-12-05' } });
    await waitFor(() => expect(lib.getLibraryPagingList).toHaveBeenLastCalledWith('org-1', { location_id: 'l2', through: '2026-12-05' }));
    fireEvent.click(await screen.findByRole('button', { name: 'At the desk: Annexed' }));
    await waitFor(() => expect(lib.stepLibraryRequest).toHaveBeenCalledWith('org-1', 'a', 'deliver'));
    expect(await screen.findByText('At the desk: Annexed, for Smith, Jane.')).toBeInTheDocument();
  });

  it('has no steps for someone who may only look', async () => {
    grant(['library.circulation.view']);
    renderAt('/organizations/org-1/library/requests/paging');
    await screen.findByRole('region', { name: 'Annex' });
    expect(screen.queryByRole('button', { name: /At the desk/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Print' })).toBeInTheDocument();
  });

  it('says when there is nothing to fetch', async () => {
    lib.getLibraryPagingList.mockResolvedValue({ items: [], total: 0, through: '2026-12-01' });
    renderAt('/organizations/org-1/library/requests/paging');
    expect(await screen.findByRole('heading', { name: 'Nothing to fetch' })).toBeInTheDocument();
  });
});

describe('a patron’s requests on their page', () => {
  it('lists them and links to place one', async () => {
    lib.getLibraryRequests.mockResolvedValue({ items: [PENDING, { ...IN_USE }], total: 12, limit: 10, offset: 0 });
    renderAt('/organizations/org-1/library/patrons/p1');
    await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ });
    fireEvent.click(within(document.getElementById('section-requests')!).getAllByRole('button')[0]);
    const section = document.getElementById('section-requests')!;
    await waitFor(() => expect(lib.getLibraryRequests).toHaveBeenCalledWith('org-1', { patron_id: 'p1', limit: 10 }));
    expect(await within(section).findByRole('link', { name: 'Herbal, v.2' })).toHaveAttribute('href', '/organizations/org-1/library/r-Herbal');
    expect(section).toHaveTextContent(/To fetch · requested/);
    expect(section).toHaveTextContent('The 2 newest of 12.');
    expect(within(section).getByRole('link', { name: 'Place a request' })).toHaveAttribute(
      'href', '/organizations/org-1/library/requests?patron=p1',
    );
  });

  it('is not shown without permission to see requests', async () => {
    grant(['library.patrons.view']);
    renderAt('/organizations/org-1/library/patrons/p1');
    await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ });
    expect(document.getElementById('section-requests')).toBeNull();
    expect(lib.getLibraryRequests).not.toHaveBeenCalled();
  });
});
