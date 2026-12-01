import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryPatronPage from '../../pages/library/LibraryPatronWorkspacePage';
import LibraryPatronsPage from '../../pages/library/LibraryPatronsPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import { today } from '../../lib/libraryDates';
import type { LibraryPatron, LibraryPatronBlock } from '../../lib/api/library';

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
    getLibraryPatrons: vi.fn(),
    getLibraryPatron: vi.fn(),
    getLibraryRequests: vi.fn(),
    getLibraryPatronBlocks: vi.fn(),
    getLibraryLoans: vi.fn(),
    createLibraryPatronBlock: vi.fn(),
    updateLibraryPatronBlock: vi.fn(),
    liftLibraryPatronBlock: vi.fn(),
    deleteLibraryPatronBlock: vi.fn(),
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

const JANE: LibraryPatron = {
  patron_id: 'p1', card_number: 'R-100', family_name: 'Smith', given_names: 'Jane', display_name: 'Smith, Jane',
  email: null, category_id: null, category_name: null, registered_on: '2026-01-05', expires_on: null,
  status: 'current', blocked: true, phone: null, address: null, affiliation: null, research_topic: null,
  identity_checked_on: null, rules_accepted_on: null, notes: null, category_registration_months: null,
  created_at: null, updated_at: null,
};

const block = (id: string, extra: Partial<LibraryPatronBlock> = {}): LibraryPatronBlock => ({
  block_id: id, patron_id: 'p1', reason: 'Damaged a map', message: null, starts_on: '2026-11-30', ends_on: null,
  state: 'in_force', lifted_at: null, lifted_by: null, lift_reason: null, created_at: '2026-11-30T10:00:00Z',
  created_by: 'Desk', updated_at: null, ...extra,
});

const IN_FORCE = block('b1', { message: 'Please see the librarian' });
const UPCOMING = block('b2', { state: 'upcoming', starts_on: '2027-01-10', ends_on: '2027-01-31', reason: 'Rule broken' });
const LIFTED = block('b3', {
  state: 'lifted', reason: 'Old fine', lifted_at: '2026-10-02T09:00:00Z', lifted_by: 'Sam Lee', lift_reason: 'Paid',
});

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/patrons" element={<LibraryPatronsPage />} />
          <Route path="/organizations/:orgId/library/patrons/:patronId" element={<LibraryPatronPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** Open the patron workspace's Blocks section, and return what is in it (not its header). */
async function blocksSection() {
  await screen.findByRole('heading', { level: 1, name: /Smith, Jane/ });
  const header = () => within(document.getElementById('section-blocks')!).getAllByRole('button')[0];
  if (header().getAttribute('aria-expanded') !== 'true') fireEvent.click(header());
  // Open, the header is another button, which names what it controls.
  await waitFor(() => expect(header()).toHaveAttribute('aria-controls'));
  return document.getElementById(header().getAttribute('aria-controls')!)!;
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryTypes.mockResolvedValue({ items: [], total: 0 });
  lib.getLibraryPatron.mockResolvedValue(JANE);
  lib.getLibraryRequests.mockResolvedValue({ items: [], total: 0, limit: 10, offset: 0 });
  lib.getLibraryPatronBlocks.mockResolvedValue({ items: [IN_FORCE, UPCOMING, LIFTED] });
  lib.getLibraryLoans.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 });
});

describe('PatronBlocks', () => {
  it('shows the blocks in force, to come and lifted, and that the patron is blocked', async () => {
    const { container } = renderAt('/organizations/org-1/library/patrons/p1');
    const section = await blocksSection();
    const list = await within(section).findByRole('list', { name: 'Blocks on Smith, Jane' });
    const entries = within(list).getAllByRole('listitem');
    expect(entries[0]).toHaveTextContent('In force');
    expect(entries[0]).toHaveTextContent('until it is lifted');
    expect(entries[0]).toHaveTextContent('Damaged a map');
    expect(entries[0]).toHaveTextContent('Told to the patron: Please see the librarian');
    expect(within(entries[0]).getAllByRole('button').map((b) => b.textContent)).toEqual(['Change', 'Lift', 'Delete']);
    expect(entries[1]).toHaveTextContent('To come');
    expect(within(entries[1]).getAllByRole('button').map((b) => b.textContent)).toEqual(['Change', 'Call off', 'Delete']);
    expect(entries[2]).toHaveTextContent(/Lifted .* by Sam Lee: Paid/);
    expect(within(entries[2]).getAllByRole('button').map((b) => b.textContent)).toEqual(['Delete']);
    expect(screen.getByText('Blocked')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('blocks the patron, asking why first', async () => {
    lib.getLibraryPatronBlocks.mockResolvedValue({ items: [] });
    lib.createLibraryPatronBlock.mockResolvedValue(IN_FORCE);
    renderAt('/organizations/org-1/library/patrons/p1');
    const section = await blocksSection();
    expect(await within(section).findByText('No blocks.')).toBeInTheDocument();
    fireEvent.click(within(section).getByRole('button', { name: 'Block patron' }));
    const form = within(section).getByRole('form', { name: 'Block Smith, Jane' });
    expect(within(form).getByLabelText('First day')).toHaveValue(today());
    fireEvent.click(within(form).getByRole('button', { name: 'Block patron' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Say why the patron is blocked.');
    expect(within(form).getByLabelText('Reason')).toHaveFocus();

    fireEvent.change(within(form).getByLabelText('Reason'), { target: { value: ' Damaged a map ' } });
    fireEvent.change(within(form).getByLabelText('Message to the patron (optional)'), { target: { value: 'See us' } });
    fireEvent.change(within(form).getByLabelText('Last day'), { target: { value: '2000-01-01' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Block patron' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('cannot end before it starts');
    fireEvent.change(within(form).getByLabelText('Last day'), { target: { value: '' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Block patron' }));
    await waitFor(() => expect(lib.createLibraryPatronBlock).toHaveBeenCalledWith('org-1', 'p1', {
      reason: 'Damaged a map', message: 'See us', starts_on: today(), ends_on: null,
    }));
    expect(await screen.findByText('Smith, Jane is blocked.')).toBeInTheDocument();
    expect(within(section).queryByRole('form')).not.toBeInTheDocument();
  });

  it('changes a block, and says why a change was refused', async () => {
    lib.updateLibraryPatronBlock.mockRejectedValueOnce(new Error('This block was lifted, so it can\'t be changed'));
    lib.updateLibraryPatronBlock.mockResolvedValueOnce({ ...IN_FORCE, ends_on: '2027-01-01' });
    renderAt('/organizations/org-1/library/patrons/p1');
    const section = await blocksSection();
    const entry = (await within(section).findAllByRole('listitem'))[0];
    fireEvent.click(within(entry).getByRole('button', { name: 'Change' }));
    const form = within(section).getByRole('form', { name: 'Change block' });
    expect(within(form).getByLabelText('Reason')).toHaveValue('Damaged a map');
    fireEvent.change(within(form).getByLabelText('Last day'), { target: { value: '2027-01-01' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save block' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('can\'t be changed');
    fireEvent.click(within(form).getByRole('button', { name: 'Save block' }));
    await waitFor(() => expect(lib.updateLibraryPatronBlock).toHaveBeenLastCalledWith('org-1', 'p1', 'b1', {
      reason: 'Damaged a map', message: 'Please see the librarian', starts_on: '2026-11-30', ends_on: '2027-01-01',
    }));
    expect(await screen.findByText('Block saved.')).toBeInTheDocument();
  });

  it('lifts a block with a reason, and calls off one to come', async () => {
    lib.liftLibraryPatronBlock.mockResolvedValue({ ...IN_FORCE, state: 'lifted' });
    renderAt('/organizations/org-1/library/patrons/p1');
    const section = await blocksSection();
    const [first, second] = await within(section).findAllByRole('listitem');
    fireEvent.click(within(first).getByRole('button', { name: 'Lift' }));
    const dialog = await screen.findByRole('dialog', { name: 'Lift this block?' });
    fireEvent.change(within(dialog).getByLabelText('Why (optional)'), { target: { value: ' Repaired ' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lift block' }));
    await waitFor(() => expect(lib.liftLibraryPatronBlock).toHaveBeenCalledWith('org-1', 'p1', 'b1', 'Repaired'));
    expect(await screen.findByText('Block lifted.')).toBeInTheDocument();

    fireEvent.click(within(second).getByRole('button', { name: 'Call off' }));
    const off = await screen.findByRole('dialog', { name: 'Call off this block?' });
    fireEvent.click(within(off).getByRole('button', { name: 'Call it off' }));
    await waitFor(() => expect(lib.liftLibraryPatronBlock).toHaveBeenLastCalledWith('org-1', 'p1', 'b2', null));
    expect(await screen.findByText('Block called off.')).toBeInTheDocument();
  });

  it('asks before deleting a block put on by mistake', async () => {
    lib.deleteLibraryPatronBlock.mockResolvedValue({ message: 'Block deleted' });
    renderAt('/organizations/org-1/library/patrons/p1');
    const section = await blocksSection();
    const entry = (await within(section).findAllByRole('listitem'))[2];
    fireEvent.click(within(entry).getByRole('button', { name: 'Delete' }));
    const confirm = await screen.findByRole('dialog', { name: 'Delete this block?' });
    expect(confirm).toHaveTextContent('Only for a block put on by mistake');
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete block' }));
    await waitFor(() => expect(lib.deleteLibraryPatronBlock).toHaveBeenCalledWith('org-1', 'p1', 'b3'));
    expect(await screen.findByText('Block deleted.')).toBeInTheDocument();
  });

  it('shows blocks, without changing them, to someone who may only look', async () => {
    grant(['library.patrons.view']);
    renderAt('/organizations/org-1/library/patrons/p1');
    const section = await blocksSection();
    await within(section).findByRole('list');
    expect(within(section).queryByRole('button')).not.toBeInTheDocument();
  });

  it('says why blocks could not be loaded', async () => {
    lib.getLibraryPatronBlocks.mockRejectedValue(new Error('Permission denied'));
    renderAt('/organizations/org-1/library/patrons/p1');
    const section = await blocksSection();
    expect(await within(section).findByRole('alert')).toHaveTextContent('Could not load blocks: Permission denied');
  });
});

describe('Blocked patrons in the list', () => {
  it('marks them and finds them', async () => {
    lib.getLibraryPatrons.mockResolvedValue({
      items: [JANE, { ...JANE, patron_id: 'p2', display_name: 'Lund, Ben', family_name: 'Lund', blocked: false }],
      total: 2, limit: 50, offset: 0,
    });
    renderAt('/organizations/org-1/library/patrons');
    const table = await screen.findByRole('table');
    expect(within(table).getByRole('rowheader', { name: /Smith, Jane/ })).toHaveTextContent('Blocked');
    expect(within(table).getByRole('rowheader', { name: /Lund, Ben/ })).not.toHaveTextContent('Blocked');
    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'blocked' } });
    await waitFor(() => expect(lib.getLibraryPatrons).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ status: 'blocked' })));
  });
});
