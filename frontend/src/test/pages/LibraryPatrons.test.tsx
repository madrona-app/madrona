import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryPatronsPage from '../../pages/library/LibraryPatronsPage';
import LibraryPatronPage from '../../pages/library/LibraryPatronWorkspacePage';
import { addMonths } from '../../lib/libraryDates';
import LibraryPatronCategoriesPage from '../../pages/library/LibraryPatronCategoriesPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { LibraryDeskPatron, LibraryPatron, LibraryPatronSummary, LibraryType } from '../../lib/api/library';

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
    getLibraryTypes: vi.fn(),
    createLibraryType: vi.fn(),
    updateLibraryType: vi.fn(),
    deleteLibraryType: vi.fn(),
    getLibraryPatrons: vi.fn(),
    getLibraryPatron: vi.fn(),
    createLibraryPatron: vi.fn(),
    updateLibraryPatron: vi.fn(),
    renewLibraryPatron: vi.fn(),
    deleteLibraryPatron: vi.fn(),
    getLibraryRequests: vi.fn(),
    getLibraryPatronBlocks: vi.fn(),
    getLibraryLoans: vi.fn(),
    getLibraryHolds: vi.fn(),
    getLibraryDeskPatron: vi.fn(),
    getLibraryCharges: vi.fn(),
    setLibraryPatronPin: vi.fn(),
    removeLibraryPatronPin: vi.fn(),
    unlockLibraryPatronPin: vi.fn(),
    unlinkLibraryPatronSignInService: vi.fn(),
    getLibraryPatronReads: vi.fn(),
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

const category = (id: string, name: string, extra: Partial<LibraryType> = {}): LibraryType => ({
  id, name, code: null, description: null, is_active: true, sort_order: 0, patron_count: 0,
  registration_months: null, created_at: null, updated_at: null, ...extra,
});
const CATEGORIES = [
  category('c1', 'Visiting researcher', { registration_months: 12, patron_count: 3, code: 'VR' }),
  category('c2', 'Staff', { associated: true }),
  category('c3', 'Retired', { is_active: false }),
];

const summary = (id: string, family: string, extra: Partial<LibraryPatronSummary> = {}): LibraryPatronSummary => ({
  patron_id: id, card_number: null, family_name: family, given_names: null, display_name: family, email: null,
  category_id: null, category_name: null, registered_on: '2026-01-05', expires_on: null, status: 'current', blocked: false, ...extra,
});

const JANE: LibraryPatron = {
  ...summary('p1', 'Smith', {
    given_names: 'Jane', display_name: 'Smith, Jane', card_number: 'R-100', email: 'jane@example.org',
    category_id: 'c1', category_name: 'Visiting researcher', expires_on: '2027-01-05',
  }),
  phone: null, address: '1 High Street', affiliation: 'A university', research_topic: 'Ship plans',
  identity_checked_on: '2026-01-05', rules_accepted_on: null, notes: 'Prefers mornings',
  category_registration_months: 12, pin_set: false, pin_set_at: null, pin_locked_until: null,
  created_at: null, updated_at: null,
};

const AT_DESK: LibraryDeskPatron = {
  patron_id: 'p1', display_name: 'Smith, Jane', card_number: 'R-100', expires_on: '2027-01-05', status: 'current', blocked: false,
  category_name: 'Visiting researcher', cannot_borrow: null, on_loan: 3, overdue: 1, owed: '4.50', currency: 'USD',
  holds_ready: [], holds_waiting: 2,
};

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/patrons" element={<LibraryPatronsPage />} />
          <Route path="/organizations/:orgId/library/patrons/categories" element={<LibraryPatronCategoriesPage />} />
          <Route path="/organizations/:orgId/library/patrons/new" element={<LibraryPatronPage />} />
          <Route path="/organizations/:orgId/library/patrons/:patronId" element={<LibraryPatronPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryTypes.mockResolvedValue({ items: CATEGORIES, total: CATEGORIES.length });
  lib.getLibraryPatronBlocks.mockResolvedValue({ items: [] });
  lib.getLibraryLoans.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 });
  lib.getLibraryHolds.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 });
  lib.getLibraryDeskPatron.mockResolvedValue(AT_DESK);
  lib.getLibraryCharges.mockResolvedValue({
    items: [], total: 0, limit: 50, offset: 0, currency: 'USD', outstanding_total: '0.00', balance: '0.00', fines_limit: null,
  });
  lib.getLibraryPatrons.mockResolvedValue({
    items: [
      summary('p1', 'Smith', { display_name: 'Smith, Jane', card_number: 'R-100', email: 'jane@example.org', category_name: 'Visiting researcher', expires_on: '2027-01-05' }),
      summary('p2', 'Zola', { status: 'expired', expires_on: '2021-01-01' }),
    ],
    total: 2, limit: 25, offset: 0,
  });
  lib.getLibraryPatron.mockResolvedValue(JANE);
  lib.getLibraryRequests.mockResolvedValue({ items: [], total: 0, limit: 10, offset: 0 });
  lib.getLibraryPatronReads.mockResolvedValue({
    items: [{
      read_id: 'r1', day: '2026-12-04', user_id: 'u1', by: 'Jo Reed', patron_id: 'p1', patron: 'Smith, Jane',
      card_number: 'R-100', what: 'loans', what_label: 'Their loans', times: 2,
    }],
    total: 1,
    kept_days: 365,
  });
});

describe('addMonths', () => {
  it('keeps the day, or the last day of a shorter month', () => {
    expect(addMonths('2026-01-31', 1)).toBe('2026-02-28');
    expect(addMonths('2024-01-31', 1)).toBe('2024-02-29');
    expect(addMonths('2026-11-30', 14)).toBe('2028-01-30');
    expect(addMonths('2026-03-15', 12)).toBe('2027-03-15');
  });
});

describe('LibraryPatronsPage', () => {
  it('lists patrons and finds them by search, category and registration', async () => {
    const { container } = renderAt('/organizations/org-1/library/patrons');
    const table = await screen.findByRole('table');
    const jane = within(table).getByRole('rowheader', { name: /Smith, Jane/ });
    expect(within(jane).getByRole('link', { name: 'Smith, Jane' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/p1');
    expect(within(jane.closest('tr')!).getAllByRole('cell').map((c) => c.textContent)).toEqual([
      'R-100', 'Visiting researcher', expect.stringMatching(/2027/),
    ]);
    const zola = within(table).getByRole('rowheader', { name: 'Zola' }).closest('tr')!;
    expect(within(zola).getAllByRole('cell').map((c) => c.textContent)).toEqual(['None', 'None', expect.stringMatching(/2021.*Ended$/)]);
    expect(screen.getByRole('link', { name: 'Register patron' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/new');
    expect(screen.getByRole('link', { name: 'Patron categories' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.change(screen.getByLabelText('Search patrons'), { target: { value: ' jane ' } });
    await waitFor(() => expect(lib.getLibraryPatrons).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ q: 'jane', offset: 0 })));
    fireEvent.change(screen.getByLabelText('Category'), { target: { value: 'c2' } });
    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'expired' } });
    await waitFor(() => expect(lib.getLibraryPatrons).toHaveBeenLastCalledWith('org-1', expect.objectContaining({
      q: 'jane', category_id: 'c2', status: 'expired',
    })));
  });

  it('offers no registration to someone who may only look', async () => {
    grant(['library.patrons.view']);
    renderAt('/organizations/org-1/library/patrons');
    await screen.findByRole('table');
    expect(screen.queryByRole('link', { name: 'Register patron' })).not.toBeInTheDocument();
  });

  it('says why it cannot list patrons', async () => {
    lib.getLibraryPatrons.mockRejectedValue(new Error('Permission denied'));
    renderAt('/organizations/org-1/library/patrons');
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load patrons: Permission denied');
  });
});

/** Open a workspace section, by its id, from its own header (not the section rail). */
function openSection(id: string) {
  const section = document.getElementById(`section-${id}`)!;
  const header = within(section).getAllByRole('button')[0];
  if (header.getAttribute('aria-expanded') !== 'true') fireEvent.click(header);
}

describe('LibraryPatronPage', { timeout: 15_000 }, () => {
  it('registers a patron, filling the end date from the category', async () => {
    lib.createLibraryPatron.mockResolvedValue({ ...JANE, patron_id: 'p9' });
    const { container } = renderAt('/organizations/org-1/library/patrons/new');
    expect(await screen.findByRole('heading', { level: 1, name: /Register patron/ })).toBeInTheDocument();
    const select = screen.getByRole('combobox', { name: 'Category' });
    await waitFor(() => expect(within(select).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'None', 'Visiting researcher', 'Staff',
    ]));
    // Registering: every part of the patron is open.
    for (const id of ['identity', 'contact', 'research', 'registration', 'notes']) {
      expect(within(document.getElementById(`section-${id}`)!).getAllByRole('button')[0]).toHaveAttribute('aria-expanded', 'true');
    }
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(screen.getByRole('button', { name: 'Register patron' }));
    expect((await screen.findAllByRole('alert'))[0]).toHaveTextContent('Enter a family name.');
    await waitFor(() => expect(screen.getByLabelText(/^Family name/)).toHaveFocus());

    fireEvent.change(screen.getByLabelText(/^Family name/), { target: { value: ' Smith ' } });
    fireEvent.change(screen.getByLabelText('Given names'), { target: { value: 'Jane' } });
    fireEvent.change(screen.getByLabelText('Registered on'), { target: { value: '2026-01-31' } });
    fireEvent.change(select, { target: { value: 'c1' } });
    await waitFor(() => expect(screen.getByLabelText('Registration ends')).toHaveValue('2027-01-31'));
    expect(screen.getByText(/Visiting researcher registrations last 1 year/)).toBeInTheDocument();
    // Another start moves it, until someone sets the end date themselves.
    fireEvent.change(screen.getByLabelText('Registered on'), { target: { value: '2026-02-01' } });
    await waitFor(() => expect(screen.getByLabelText('Registration ends')).toHaveValue('2027-02-01'));
    fireEvent.change(screen.getByLabelText('Registration ends'), { target: { value: '' } });
    fireEvent.change(screen.getByLabelText('Registered on'), { target: { value: '2026-02-02' } });
    expect(screen.getByLabelText('Registration ends')).toHaveValue('');
    expect(lib.updateLibraryPatron).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Register patron' }));
    await waitFor(() => expect(lib.createLibraryPatron).toHaveBeenCalledWith('org-1', expect.objectContaining({
      family_name: 'Smith', given_names: 'Jane', category_id: 'c1', registered_on: '2026-02-02',
      expires_on: null, card_number: null, notes: null,
    })));
    // Opens the new patron's own page.
    await waitFor(() => expect(lib.getLibraryPatron).not.toHaveBeenCalled());
    expect(await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ })).toBeInTheDocument();
  });

  it('shows a patron, saves changes as they are made, renews them, and asks before deleting', async () => {
    lib.updateLibraryPatron.mockImplementation(async (_o, _p, body) => ({ ...JANE, ...body }) as never);
    lib.renewLibraryPatron.mockResolvedValue({ ...JANE, expires_on: '2028-01-05' });
    lib.deleteLibraryPatron.mockResolvedValue({ message: 'Patron deleted' });
    const { container } = renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ })).toBeInTheDocument();
    expect(screen.getByText(/Visiting researcher · Card R-100 · Registered until/)).toBeInTheDocument();
    openSection('registration');
    expect(screen.getByLabelText('Registration ends')).toHaveValue('2027-01-05');
    expect(screen.queryByRole('button', { name: /Save patron/ })).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    openSection('contact');
    expect(screen.getByLabelText('Address')).toHaveValue('1 High Street');
    openSection('notes');
    const notes = screen.getByLabelText('Notes');
    fireEvent.change(notes, { target: { value: 'Afternoons now' } });
    fireEvent.blur(notes);
    await waitFor(() => expect(lib.updateLibraryPatron).toHaveBeenCalledWith('org-1', 'p1', expect.objectContaining({
      notes: 'Afternoons now', address: '1 High Street', expires_on: '2027-01-05',
    })));

    // A change that would be wrong is marked, and not sent.
    openSection('identity');
    const family = screen.getByLabelText(/^Family name/);
    fireEvent.change(family, { target: { value: ' ' } });
    fireEvent.blur(family);
    expect((await screen.findAllByRole('alert'))[0]).toHaveTextContent('Enter a family name.');
    expect(lib.updateLibraryPatron).toHaveBeenCalledTimes(1);
    fireEvent.change(family, { target: { value: 'Smith' } });
    fireEvent.blur(family);

    openSection('registration');
    fireEvent.click(screen.getByRole('button', { name: 'Renew for 1 year' }));
    await waitFor(() => expect(screen.getByLabelText('Registration ends')).toHaveValue('2028-01-05'));
    expect(lib.renewLibraryPatron).toHaveBeenCalledWith('org-1', 'p1');
    expect(await screen.findByText(/Renewed until/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Delete record' }));
    const confirm = await screen.findByRole('dialog', { name: 'Delete Smith, Jane?' });
    expect(confirm).toHaveTextContent('Their history keeps only that they were registered and changed');
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete patron' }));
    await waitFor(() => expect(lib.deleteLibraryPatron).toHaveBeenCalledWith('org-1', 'p1'));
    expect(await screen.findByRole('heading', { level: 1, name: 'Patrons' })).toBeInTheDocument();
    expect(await screen.findByText('Deleted Smith, Jane.')).toBeInTheDocument();
  });

  it('opens on how they stand: what they have, owe and want, before who they are', async () => {
    const { container } = renderAt('/organizations/org-1/library/patrons/p1');
    const glance = await screen.findByRole('region', { name: 'At a glance' });
    expect(within(glance).getAllByRole('listitem').map((f) => f.textContent)).toEqual([
      '3 on loan', '1 overdue', '$4.50 owed', '2 on hold',
    ]);
    expect(within(glance).getByRole('link', { name: 'Check out or renew loans' }))
      .toHaveAttribute('href', '/organizations/org-1/library/loans?patron=p1');
    expect(within(glance).queryByRole('button')).not.toBeInTheDocument();
    const sections = [...container.querySelectorAll('.workspace-section')].map((el) => el.id.replace('section-', ''));
    expect(sections.slice(0, 7)).toEqual(['loans', 'holds', 'charges', 'blocks', 'requests', 'notices', 'identity']);
    expect(await screen.findByText('Nothing on loan.')).toBeInTheDocument();
    expect(await screen.findByText('No holds.')).toBeInTheDocument();
    // Closed, they say what is in them.
    expect(container.querySelector('#section-charges')).toHaveTextContent('$4.50 owed');
    expect(container.querySelector('#section-registration')).toHaveTextContent('Visiting researcher · until Jan 5, 2027');
    // Opening one closes the rest.
    openSection('blocks');
    expect(container.querySelector('#section-loans')).toHaveTextContent('3 on loan · 1 overdue');
    expect(container.querySelector('#section-holds')).toHaveTextContent('2 waiting');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('renews a registration that has ended, where it says they can’t borrow', async () => {
    const ended = { status: 'expired' as const, expires_on: '2025-01-05' };
    lib.getLibraryPatron.mockResolvedValue({ ...JANE, ...ended });
    lib.getLibraryDeskPatron.mockResolvedValue({ ...AT_DESK, ...ended, cannot_borrow: 'Smith, Jane’s registration ended on January 5, 2025.' });
    lib.renewLibraryPatron.mockResolvedValue({ ...JANE, expires_on: '2027-12-08' });
    renderAt('/organizations/org-1/library/patrons/p1');
    const glance = await screen.findByRole('region', { name: 'At a glance' });
    expect(glance).toHaveTextContent('registration ended on January 5, 2025');
    lib.getLibraryDeskPatron.mockResolvedValue(AT_DESK);
    fireEvent.click(within(glance).getByRole('button', { name: 'Renew registration' }));
    await waitFor(() => expect(lib.renewLibraryPatron).toHaveBeenCalledWith('org-1', 'p1'));
    expect(await screen.findByText('Renewed until Dec 8, 2027.')).toBeInTheDocument();
    await waitFor(() => expect(glance).not.toHaveTextContent('registration ended'));
    expect(within(glance).queryByRole('button', { name: 'Renew registration' })).not.toBeInTheDocument();
  });

  it('says once that they are blocked', async () => {
    lib.getLibraryPatron.mockResolvedValue({ ...JANE, blocked: true });
    lib.getLibraryDeskPatron.mockResolvedValue({ ...AT_DESK, blocked: true, cannot_borrow: 'Smith, Jane is blocked, so they can’t borrow.' });
    renderAt('/organizations/org-1/library/patrons/p1');
    await screen.findByRole('region', { name: 'At a glance' });
    expect(screen.getByText(/Blocked: Smith, Jane/)).toBeInTheDocument();
    expect(screen.queryByText('Smith, Jane is blocked, so they can’t borrow.')).not.toBeInTheDocument();
  });

  it('opens on who they are for staff who don’t see loans', async () => {
    grant(['library.patrons.view', 'library.patrons.edit']);
    renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByLabelText(/^Family name/)).toHaveValue('Smith');
    expect(screen.getByLabelText('Registration ends')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'At a glance' })).not.toBeInTheDocument();
    expect(lib.getLibraryDeskPatron).not.toHaveBeenCalled();
  });

  it('offers no renewal when the registration does not end or has no period', async () => {
    lib.getLibraryPatron.mockResolvedValue({ ...JANE, expires_on: null });
    renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Renew/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Registration does not end/)).toBeInTheDocument();
  });

  it('shows someone who may only look the details, without fields to change', async () => {
    grant(['library.patrons.view']);
    lib.getLibraryPatron.mockResolvedValue({ ...JANE, status: 'expired', expires_on: '2025-01-05' });
    const { container } = renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ })).toBeInTheDocument();
    openSection('contact');
    const address = screen.getByText('Address', { selector: 'dt' });
    expect(address.nextElementSibling).toHaveTextContent('1 High Street');
    expect(screen.getByText(/Registration ended/)).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete record' })).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it("shows the library's administrators who saw the patron's details, and no one else", async () => {
    const { unmount } = renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ })).toBeInTheDocument();
    openSection('reads');
    expect(await screen.findByRole('rowheader', { name: 'Jo Reed' })).toBeInTheDocument();
    expect(screen.getByText('Their loans')).toBeInTheDocument();
    expect(lib.getLibraryPatronReads).toHaveBeenCalledWith('org-1', { patron_id: 'p1', limit: 20 });
    unmount();

    vi.clearAllMocks();
    grant(['library.patrons.view', 'library.patrons.edit', 'library.circulation.view']);
    renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ })).toBeInTheDocument();
    expect(document.getElementById('section-sharing')).not.toBeNull();
    expect(document.getElementById('section-reads')).toBeNull();
    expect(lib.getLibraryPatronReads).not.toHaveBeenCalled();
  });

  it('says plainly when the patron is blocked', async () => {
    lib.getLibraryPatron.mockResolvedValue({ ...JANE, blocked: true });
    renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByText(/Blocked: Smith, Jane can.t place requests, be handed anything or borrow/)).toBeInTheDocument();
  });

  it('sets the PIN the patron chooses, never showing it, and removes it', async () => {
    lib.setLibraryPatronPin.mockResolvedValue({ ...JANE, pin_set: true, pin_set_at: '2026-12-06T15:00:00Z' });
    lib.removeLibraryPatronPin.mockResolvedValue({ ...JANE });
    const { container } = renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ })).toBeInTheDocument();
    openSection('pin');
    expect(screen.getByText('No PIN.')).toBeInTheDocument();
    // The form takes focus from its button, and gives it back when cancelled.
    const setPin = screen.getByRole('button', { name: 'Set a PIN' });
    setPin.focus();
    fireEvent.click(setPin);
    expect(within(screen.getByRole('form', { name: 'Set a PIN' })).getByLabelText('New PIN')).toHaveFocus();
    fireEvent.click(within(screen.getByRole('form', { name: 'Set a PIN' })).getByRole('button', { name: 'Cancel' }));
    expect(screen.getByRole('button', { name: 'Set a PIN' })).toHaveFocus();
    fireEvent.click(screen.getByRole('button', { name: 'Set a PIN' }));
    const form = screen.getByRole('form', { name: 'Set a PIN' });
    fireEvent.change(within(form).getByLabelText('New PIN'), { target: { value: '12' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save PIN' }));
    expect(within(form).getByRole('alert')).toHaveTextContent('A PIN has at least 4 characters.');
    fireEvent.change(within(form).getByLabelText('New PIN'), { target: { value: '1357' } });
    fireEvent.change(within(form).getByLabelText('The PIN again'), { target: { value: '1358' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save PIN' }));
    expect(within(form).getByRole('alert')).toHaveTextContent('The two PINs are not the same.');
    expect(lib.setLibraryPatronPin).not.toHaveBeenCalled();
    fireEvent.change(within(form).getByLabelText('The PIN again'), { target: { value: '1357' } });
    expect(within(form).getByLabelText('New PIN')).toHaveAttribute('type', 'password');
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(form).getByRole('button', { name: 'Save PIN' }));
    await waitFor(() => expect(lib.setLibraryPatronPin).toHaveBeenCalledWith('org-1', 'p1', '1357'));
    expect(await screen.findByText(/Has a PIN, set/)).toBeInTheDocument();
    expect(screen.queryByRole('form', { name: 'Set a PIN' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Remove PIN' }));
    await waitFor(() => expect(lib.removeLibraryPatronPin).toHaveBeenCalledWith('org-1', 'p1'));
    expect(await screen.findByText('No PIN.')).toBeInTheDocument();
  });

  it('shows a linked sign-in service account, and unlinks it', async () => {
    lib.getLibraryPatron.mockResolvedValue({
      ...JANE, sign_in_service: { issuer: 'https://login.example.gov', linked_at: '2026-12-01T15:00:00Z', last_used_at: null },
    });
    lib.unlinkLibraryPatronSignInService.mockResolvedValue({ ...JANE, sign_in_service: null });
    renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ })).toBeInTheDocument();
    openSection('pin');
    expect(screen.getByText(/Has linked their account at the library.s sign-in service/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Unlink the sign-in service' }));
    await waitFor(() => expect(lib.unlinkLibraryPatronSignInService).toHaveBeenCalledWith('org-1', 'p1'));
  });

  it('says when too many wrong PINs locked it, and unlocks it', async () => {
    const locked = { ...JANE, pin_set: true, pin_set_at: '2026-12-01T10:00:00Z', pin_locked_until: '2026-12-06T15:15:00Z' };
    lib.getLibraryPatron.mockResolvedValue(locked);
    lib.unlockLibraryPatronPin.mockResolvedValue({ ...locked, pin_locked_until: null });
    renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ })).toBeInTheDocument();
    openSection('pin');
    expect(screen.getByText(/Locked after too many wrong PINs, until/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Unlock PIN' }));
    await waitFor(() => expect(lib.unlockLibraryPatronPin).toHaveBeenCalledWith('org-1', 'p1'));
    await waitFor(() => expect(screen.queryByText(/Locked after too many wrong PINs/)).not.toBeInTheDocument());
    expect(screen.getByRole('button', { name: 'Change PIN' })).toBeInTheDocument();
  });

  it('shows whether there is a PIN, without changing it, to someone who may only look', async () => {
    grant(['library.patrons.view']);
    lib.getLibraryPatron.mockResolvedValue({ ...JANE, pin_set: true, pin_set_at: '2026-12-01T10:00:00Z' });
    renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ })).toBeInTheDocument();
    openSection('pin');
    expect(screen.getByText(/Has a PIN, set/)).toBeInTheDocument();
    for (const name of ['Set a PIN', 'Change PIN', 'Remove PIN', 'Unlock PIN']) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    }
  });

  it('says why a patron could not be loaded', async () => {
    lib.getLibraryPatron.mockRejectedValue(new Error('Patron not found'));
    renderAt('/organizations/org-1/library/patrons/nope');
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the patron: Patron not found');
  });
});

describe('LibraryPatronCategoriesPage', () => {
  it('lists categories with their period and patrons, and checks the period', async () => {
    lib.createLibraryType.mockResolvedValue(category('c9', 'Student', { registration_months: 6 }));
    const { container } = renderAt('/organizations/org-1/library/patrons/categories');
    const table = await screen.findByRole('table', { name: 'Patron categories' });
    const row = within(table).getByRole('rowheader', { name: /Visiting researcher/ }).closest('tr')!;
    expect(within(row).getAllByRole('cell').map((c) => c.textContent)).toEqual(['VR', '1 year', 'External', '3']);
    const staff = within(table).getByRole('rowheader', { name: /Staff/ }).closest('tr')!;
    expect(within(staff).getAllByRole('cell').map((c) => c.textContent)).toEqual(['None', 'Does not end', 'Internal', '0']);
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(screen.getByRole('button', { name: 'New patron category' }));
    const form = await screen.findByRole('form', { name: 'New patron category' });
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Student' } });
    fireEvent.change(within(form).getByLabelText('Registration lasts (months)'), { target: { value: '0' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add patron category' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('from 1 to 1200');
    expect(within(form).getByLabelText('Registration lasts (months)')).toHaveFocus();
    fireEvent.change(within(form).getByLabelText('Registration lasts (months)'), { target: { value: '6' } });
    expect(within(form).getByLabelText('In use (offered when registering a patron)')).toBeChecked();
    const associated = within(form).getByLabelText('Its patrons belong to the library or its parent organization');
    expect(associated).not.toBeChecked();
    expect(associated).toHaveAccessibleDescription(/count them as internal users/);
    fireEvent.click(associated);
    const holds = within(form).getByLabelText('Holds at once');
    expect(holds).toHaveAccessibleDescription(/Leave empty for no limit/);
    fireEvent.change(holds, { target: { value: '0' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add patron category' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('from 1 to 1000');
    expect(holds).toHaveFocus();
    fireEvent.change(holds, { target: { value: '5' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add patron category' }));
    await waitFor(() => expect(lib.createLibraryType).toHaveBeenCalledWith('org-1', 'patron-categories', {
      name: 'Student', code: null, description: null, sort_order: 0, is_active: true, registration_months: 6,
      associated: true, max_holds: 5,
    }));
  });

  it('says why a category patrons have cannot be deleted', async () => {
    renderAt('/organizations/org-1/library/patrons/categories');
    fireEvent.click(await screen.findByRole('button', { name: 'Visiting researcher' }));
    const form = await screen.findByRole('form', { name: 'Edit Visiting researcher' });
    expect(within(form).getByLabelText('Registration lasts (months)')).toHaveValue(12);
    fireEvent.click(within(form).getByRole('button', { name: 'Delete patron category' }));
    expect(await screen.findByRole('dialog', { name: 'Delete Visiting researcher?' })).toHaveTextContent(
      '3 patrons have it, so it cannot be deleted. Give them another patron category first, or mark it not in use.',
    );
  });

  it('shows the details to someone who may only look', async () => {
    grant(['library.view', 'library.patrons.view']);
    renderAt('/organizations/org-1/library/patrons/categories');
    expect(await screen.findByRole('table', { name: 'Patron categories' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New patron category' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Visiting researcher' }));
    const panel = await screen.findByRole('dialog', { name: 'Visiting researcher' });
    expect(within(panel).getByText('Registration lasts').nextElementSibling).toHaveTextContent('1 year');
    expect(within(panel).getByText('Counted as').nextElementSibling).toHaveTextContent('External users');
    expect(within(panel).getByText('Patrons').nextElementSibling).toHaveTextContent('3');
    expect(screen.queryByRole('form')).not.toBeInTheDocument();
  });
});
