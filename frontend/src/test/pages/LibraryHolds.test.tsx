import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryHoldsPage from '../../pages/library/LibraryHoldsPage';
import LibraryLoansPage from '../../pages/library/LibraryLoansPage';
import PatronHolds from '../../components/library/PatronHolds';
import RecordHolds from '../../components/library/RecordHolds';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import { formatDayShort } from '@/lib/formatters';
import { holdState, ordinal, shelvingNotice } from '../../components/library/holdText';
import type { BibHolding, BibItem, LibraryHold, LibraryLoan, LibraryRequestItem } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryHolds: vi.fn(),
    getLibraryHoldsToPull: vi.fn(),
    placeLibraryHold: vi.fn(),
    putAsideLibraryCopy: vi.fn(),
    cancelLibraryHold: vi.fn(),
    updateLibraryHold: vi.fn(),
    clearLibraryHoldShelf: vi.fn(),
    getLibraryPatron: vi.fn(),
    getLibraryLoans: vi.fn(),
    checkInLibraryCopy: vi.fn(),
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
  item_id: `i-${title}`, holding_id: 'h1', bib_record_id: 'r1', title, statement_of_responsibility: null,
  barcode: `B-${title}`, copy_number: null, enumeration: null, chronology: null, call_number: 'QH1',
  location_id: null, location_path: 'Main, Stacks', status: 'awaiting_pickup', restricted: false, not_for_loan: false, ...extra,
});

const ADA = { patron_id: 'p1', display_name: 'Okafor, Ada', card_number: 'P-1', expires_on: null, status: 'current' as const, blocked: false };
const BEN = { ...ADA, patron_id: 'p2', display_name: 'Lund, Ben', card_number: 'P-2' };

const hold = (id: string, extra: Partial<LibraryHold> = {}): LibraryHold => ({
  hold_id: id, status: 'waiting', patron: ADA, record: { bib_record_id: 'r1', title: 'Field guide', statement_of_responsibility: null },
  item: null, item_level: false, queue_position: 1, suspended: false, lapsed: false, suspended_until: null, expires_on: null,
  notes: null, cancel_reason: null, placed_online: false, placed_at: '2026-12-01T10:00:00Z', placed_by: 'Desk',
  ready_at: null, pickup_by: null, past_pickup: false, loan_id: null, closed_at: null, closed_by: null, ...extra,
});

const READY = hold('h-ready', { status: 'ready', patron: BEN, item: item('Field guide', { copy_number: '2', barcode: 'H-2' }), queue_position: null, pickup_by: '2026-12-09', ready_at: '2026-12-02T10:00:00Z' });
const LATE = hold('h-late', { status: 'ready', item: item('Atlas'), record: { bib_record_id: 'r2', title: 'Atlas', statement_of_responsibility: null }, queue_position: null, pickup_by: '2026-11-28', past_pickup: true });
const WAITING = hold('h-wait', { queue_position: 2 });
const SUSPENDED = hold('h-susp', { patron: BEN, suspended: true, suspended_until: '2026-12-20' });

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/holds" element={<LibraryHoldsPage />} />
          <Route path="/organizations/:orgId/library/loans" element={<LibraryLoansPage />} />
          <Route path="/patron" element={<PatronHolds orgId="org-1" patronId="p1" canPlace />} />
          <Route path="/record" element={<RecordHolds orgId="org-1" recordId="r1" title="Field guide" holdings={HOLDINGS} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const copy = (id: string, extra: Partial<BibItem>) => ({ item_id: id, withdrawn: false, copy_number: null, enumeration: null, chronology: null, barcode: null, ...extra }) as BibItem;
const HOLDINGS = [{
  holding_id: 'h1', items: [copy('i1', { copy_number: '1', barcode: 'H-1' }), copy('i2', { copy_number: '2', barcode: 'H-2' }), copy('i3', { withdrawn: true })],
}] as unknown as BibHolding[];

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryHolds.mockImplementation(async (_org, params) => {
    const items = params?.status === 'ready' ? [LATE, READY]
      : params?.status === 'waiting' ? [WAITING, SUSPENDED]
        : params?.status === 'closed' ? []
          : [LATE, READY, WAITING, SUSPENDED];
    return { items: params?.limit === 1 ? items.slice(0, 1) : items, total: items.length, limit: params?.limit ?? 25, offset: 0 };
  });
  lib.getLibraryHoldsToPull.mockResolvedValue({ items: [
    { item: item('Field guide', { barcode: 'H-1', status: 'available', location_path: 'Main, Stacks', call_number: 'QH1' }), hold: WAITING },
  ] });
});

describe('LibraryHoldsPage', () => {
  it('shows the hold shelf, the day to collect by, and the queue', async () => {
    const { container } = renderAt('/organizations/org-1/library/holds');
    expect(await screen.findByText('2 on the hold shelf · 2 waiting')).toBeInTheDocument();
    const table = await screen.findByRole('table');
    const late = within(table).getByRole('rowheader', { name: /Atlas/ }).closest('tr')!;
    expect(late).toHaveTextContent(`Not collected by ${formatDayShort('2026-11-28')}`);
    const ready = within(table).getByRole('rowheader', { name: /Field guide/ }).closest('tr')!;
    expect(ready).toHaveTextContent(`Collect by ${formatDayShort('2026-12-09')}`);
    expect(ready).toHaveTextContent('Barcode H-2');
    expect(within(ready).getByRole('link', { name: 'Lund, Ben' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/p2');
    // A copy on the hold shelf can't be suspended, only cancelled.
    expect(within(ready).getAllByRole('button').map((b) => b.textContent)).toEqual(['Cancel']);
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'waiting' } });
    const row = (await screen.findByText('2nd in the queue')).closest('tr')!;
    expect(within(row).getByRole('rowheader')).toHaveTextContent('Field guide');
    expect(within(row).getAllByRole('button').map((b) => b.textContent)).toEqual(['Suspend', 'Cancel']);
    expect(screen.getByText(`Suspended until ${formatDayShort('2026-12-20')}`)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Resume the hold: Field guide, for Lund, Ben/ })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Search holds'), { target: { value: ' guide ' } });
    await waitFor(() => expect(lib.getLibraryHolds).toHaveBeenLastCalledWith('org-1', expect.objectContaining({
      status: 'waiting', q: 'guide', offset: 0,
    })));
  });

  it('places a hold by card and barcode, on the title or one copy', async () => {
    lib.placeLibraryHold.mockResolvedValueOnce(hold('h-new', { queue_position: 3 }));
    renderAt('/organizations/org-1/library/holds');
    const form = await screen.findByRole('form', { name: 'Place a hold' });
    fireEvent.click(within(form).getByRole('button', { name: 'Place hold' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the patron’s card number.');
    fireEvent.change(within(form).getByLabelText('Card number'), { target: { value: ' P-1 ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Place hold' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the barcode of a copy of the title.');
    expect(within(form).getByLabelText('Barcode of a copy')).toHaveAccessibleDescription(/first copy back fills it/);
    fireEvent.change(within(form).getByLabelText('Barcode of a copy'), { target: { value: 'H-2' } });
    fireEvent.click(within(form).getByLabelText(/This copy only/));
    fireEvent.click(within(form).getByRole('button', { name: 'Place hold' }));
    await waitFor(() => expect(lib.placeLibraryHold).toHaveBeenCalledWith('org-1', {
      card_number: 'P-1', barcode: 'H-2', item_level: true, expires_on: null,
    }));
    expect(await screen.findByText('Hold placed: Field guide, for Okafor, Ada; 3rd in the queue.', { selector: 'li' })).toBeInTheDocument();
  });

  it('puts a copy pulled from the shelf aside, saying for whom where the desk can see it', async () => {
    lib.putAsideLibraryCopy.mockResolvedValueOnce(READY);
    renderAt('/organizations/org-1/library/holds');
    const form = await screen.findByRole('form', { name: 'Put a copy aside' });
    fireEvent.change(within(form).getByLabelText('Barcode'), { target: { value: ' H-2 ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Put aside' }));
    await waitFor(() => expect(lib.putAsideLibraryCopy).toHaveBeenCalledWith('org-1', { barcode: 'H-2' }));
    expect(await screen.findByText(
      `Field guide (H-2): Put it on the hold shelf for Lund, Ben (card P-2), to collect by ${formatDayShort('2026-12-09')}.`,
      { selector: 'li' },
    )).toBeInTheDocument();
  });

  it('lists the copies to pull in shelf order, to print', async () => {
    const print = vi.spyOn(window, 'print').mockImplementation(() => {});
    const { container } = renderAt('/organizations/org-1/library/holds');
    fireEvent.change(await screen.findByLabelText('Show'), { target: { value: 'pull' } });
    const table = await screen.findByRole('table', { name: /Copies to pull for holds, in shelf order/ });
    const row = within(table).getByRole('rowheader', { name: /Field guide/ }).closest('tr')!;
    expect(within(row).getAllByRole('cell').map((c) => c.textContent)).toEqual([
      'Main, Stacks', 'QH1', expect.stringContaining('Okafor, Ada'),
    ]);
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(screen.getByRole('button', { name: 'Print the list' }));
    expect(print).toHaveBeenCalled();
    print.mockRestore();
  });

  it('clears the hold shelf and says where each copy goes now', async () => {
    lib.clearLibraryHoldShelf.mockResolvedValueOnce({
      expired: 1, lapsed: 2, copies: [{ item: item('Atlas', { barcode: 'R-1' }), hold: { ...READY, patron: BEN, pickup_by: '2026-12-10' } }],
    });
    renderAt('/organizations/org-1/library/holds');
    fireEvent.click(await screen.findByRole('button', { name: 'Clear the hold shelf' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Clear the hold shelf' }));
    await waitFor(() => expect(lib.clearLibraryHoldShelf).toHaveBeenCalledWith('org-1'));
    expect(await screen.findByText('Hold shelf cleared: 1 not collected in time, 2 no longer needed.', { selector: 'li' })).toBeInTheDocument();
    expect(screen.getByText(
      `Atlas (R-1): now for Lund, Ben (card P-2), to collect by ${formatDayShort('2026-12-10')}. Give it a new slip.`,
    )).toBeInTheDocument();
  });

  it('cancels with a reason, and suspends until a day', async () => {
    lib.cancelLibraryHold.mockResolvedValueOnce({ hold: { ...READY, status: 'cancelled' }, copy_now: { item: READY.item!, hold: null } });
    lib.updateLibraryHold.mockResolvedValueOnce({ ...WAITING, suspended: true });
    renderAt('/organizations/org-1/library/holds');
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel the hold: Field guide, for Lund, Ben (card P-2)' }));
    let dialog = await screen.findByRole('dialog', { name: 'Cancel this hold?' });
    expect(dialog).toHaveTextContent('goes to the next hold, or back to the shelf');
    fireEvent.change(within(dialog).getByLabelText('Reason (optional)'), { target: { value: ' Moved away ' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel hold' }));
    await waitFor(() => expect(lib.cancelLibraryHold).toHaveBeenCalledWith('org-1', 'h-ready', 'Moved away'));
    expect(await screen.findByText('Field guide (H-2): no one else is waiting; back to the shelf.')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'waiting' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Suspend the hold: Field guide, for Okafor, Ada (card P-1)' }));
    dialog = await screen.findByRole('dialog', { name: 'Suspend this hold?' });
    fireEvent.change(within(dialog).getByLabelText('Starts again on'), { target: { value: '2027-01-04' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Suspend' }));
    await waitFor(() => expect(lib.updateLibraryHold).toHaveBeenCalledWith('org-1', 'h-wait', { suspended_until: '2027-01-04' }));
  });

  it('says when a closed hold no longer names its patron', async () => {
    lib.getLibraryHolds.mockResolvedValue({
      items: [
        hold('h8', { status: 'cancelled', patron: null, anonymized: true, queue_position: null }),
        hold('h9', { status: 'cancelled', patron: null, queue_position: null, item: item('Atlas'),
          record: { bib_record_id: 'r2', title: 'Atlas', statement_of_responsibility: null } }),
      ],
      total: 2, limit: 50, offset: 0,
    });
    renderAt('/organizations/org-1/library/holds');
    const table = await screen.findByRole('table');
    expect(table).toHaveTextContent('Patron not kept');
    expect(table).toHaveTextContent('A deleted patron');
  });

  it('shows holds only, without the desk, to someone who may not act', async () => {
    grant(['library.circulation.view']);
    renderAt('/organizations/org-1/library/holds');
    await screen.findByRole('table');
    expect(screen.queryByRole('form', { name: 'Place a hold' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Clear the hold shelf' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Cancel the hold/ })).not.toBeInTheDocument();
    expect(screen.getByText('Lund, Ben')).not.toHaveAttribute('href');
  });
});

describe('checking in a copy a hold wants', () => {
  it('tells the desk, where it can see it, to take it to the hold shelf', async () => {
    const back: LibraryLoan = {
      loan_id: 'l1', patron: ADA, item: item('Field guide', { barcode: 'H-1', status: 'awaiting_pickup' }),
      loan_policy: null, loaned_at: '2026-11-01T10:00:00Z', loaned_by: null, due_at: '2026-11-22T04:59:00Z', overdue: false,
      renewals: 0, last_renewed_at: null, returned_at: '2026-12-02T10:00:00Z', returned_by: 'Desk', put_aside_for: READY,
    };
    lib.getLibraryLoans.mockResolvedValue({ items: [], total: 0, limit: 25, offset: 0 });
    lib.checkInLibraryCopy.mockResolvedValueOnce(back);
    renderAt('/organizations/org-1/library/loans');
    const form = await screen.findByRole('form', { name: 'Check in' });
    fireEvent.change(within(form).getByLabelText('Barcode'), { target: { value: 'H-1' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Check in' }));
    expect(await screen.findByText(
      `Field guide: Put it on the hold shelf for Lund, Ben (card P-2), to collect by ${formatDayShort('2026-12-09')}.`,
      { selector: 'p' },
    )).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByRole('button', { name: 'Done' })).not.toBeInTheDocument();
    expect(screen.queryByText(/Put it on the hold shelf/, { selector: 'p.font-medium' })).not.toBeInTheDocument();
  });
});

describe('PatronHolds', () => {
  it('lists the patron’s holds, those to collect first, and links to place more', async () => {
    lib.getLibraryHolds.mockResolvedValue({ items: [{ ...READY, patron: ADA }, WAITING], total: 2, limit: 20, offset: 0 });
    renderAt('/patron');
    expect(await screen.findByText('1 on the hold shelf to collect')).toBeInTheDocument();
    expect(lib.getLibraryHolds).toHaveBeenCalledWith('org-1', { status: 'open', patron_id: 'p1', limit: 20 });
    expect(screen.getByText('2nd in the queue')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Place a hold for this patron' })).toHaveAttribute('href', '/organizations/org-1/library/holds?patron=p1');
  });
});

describe('RecordHolds', () => {
  it('shows the queue and places a hold on any copy, or one', async () => {
    lib.getLibraryHolds.mockResolvedValue({ items: [READY, WAITING], total: 2, limit: 50, offset: 0 });
    lib.placeLibraryHold.mockResolvedValue(hold('h-new', { queue_position: 3 }));
    const { container } = renderAt('/record');
    expect(await screen.findByText('Lund, Ben (card P-2)')).toBeInTheDocument();
    expect(lib.getLibraryHolds).toHaveBeenCalledWith('org-1', { status: 'open', bib_record_id: 'r1', limit: 50 });
    expect(screen.queryByRole('form', { name: 'Place a hold on this title' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Place a hold on this title' }));
    let form = screen.getByRole('form', { name: 'Place a hold on this title' });
    const copies = within(form).getByLabelText('Copy');
    // Withdrawn copies are not offered.
    expect(within(copies).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Any copy: the first back', 'Copy 1 (H-1), this copy only', 'Copy 2 (H-2), this copy only',
    ]);
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.change(within(form).getByLabelText('Card number'), { target: { value: 'P-3' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Place hold' }));
    await waitFor(() => expect(lib.placeLibraryHold).toHaveBeenCalledWith('org-1', {
      card_number: 'P-3', bib_record_id: 'r1', expires_on: null,
    }));
    // Placed: the form closes, and focus is back on its button.
    await waitFor(() => expect(screen.getByRole('button', { name: 'Place a hold on this title' })).toHaveFocus());
    fireEvent.click(screen.getByRole('button', { name: 'Place a hold on this title' }));
    form = screen.getByRole('form', { name: 'Place a hold on this title' });
    fireEvent.change(within(form).getByLabelText('Card number'), { target: { value: 'P-3' } });
    fireEvent.change(within(form).getByLabelText('Copy'), { target: { value: 'i2' } });
    fireEvent.change(within(form).getByLabelText('Not needed after (optional)'), { target: { value: '2027-02-01' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Place hold' }));
    await waitFor(() => expect(lib.placeLibraryHold).toHaveBeenLastCalledWith('org-1', {
      card_number: 'P-3', item_id: 'i2', item_level: true, expires_on: '2027-02-01',
    }));
  });
});

describe('holdText', () => {
  it('says where a hold stands', () => {
    expect([1, 2, 3, 4, 11, 12, 13, 21, 22, 101].map(ordinal)).toEqual(
      ['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '22nd', '101st'],
    );
    expect(holdState(hold('a', { queue_position: 1, expires_on: '2027-01-31' }))).toBe(`1st in the queue, needed by ${formatDayShort('2027-01-31')}`);
    expect(holdState(hold('b', { lapsed: true, expires_on: '2026-11-30' }))).toBe(`No longer needed after ${formatDayShort('2026-11-30')}`);
    expect(holdState(hold('c', { status: 'cancelled', cancel_reason: 'Bought it' }))).toBe('Cancelled: Bought it');
    expect(holdState(hold('d', { status: 'fulfilled' }))).toBe('Borrowed');
    expect(shelvingNotice({ item: item('Atlas', { barcode: null }), hold: null })).toBe('Atlas: no one else is waiting; back to the shelf.');
  });
});
