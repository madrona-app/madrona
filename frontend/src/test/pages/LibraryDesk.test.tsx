/**
 * The loan desk, with a scanner: it types what it reads and presses Enter,
 * whatever is on the screen by then.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryLoansPage from '../../pages/library/LibraryLoansPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { ApiError } from '../../lib/apiClient';
import { checkA11y } from '../a11y';
import type { LibraryDeskPatron, LibraryHold, LibraryLoan, LibraryPatronSummary, LibraryRequestItem } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryLoans: vi.fn(),
    checkOutLibraryLoan: vi.fn(),
    checkInLibraryCopy: vi.fn(),
    findLibraryPatronByCard: vi.fn(),
    getLibraryDeskPatron: vi.fn(),
    getLibraryPatrons: vi.fn(),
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

const patron = (id: string, name: string, extra: Partial<LibraryDeskPatron> = {}): LibraryDeskPatron => ({
  patron_id: id, display_name: name, card_number: `P-${id}`, expires_on: '2027-01-05', status: 'current', blocked: false,
  category_name: 'Adult', cannot_borrow: null, on_loan: 0, overdue: 0, owed: '0.00', currency: 'USD', holds_ready: [],
  holds_waiting: 0, ...extra,
});
const ADA = patron('ada', 'Okafor, Ada', { on_loan: 2, overdue: 1, owed: '4.50' });
const BEN = patron('ben', 'Lund, Ben');
const PATRONS = [ADA, BEN];

const item = (title: string): LibraryRequestItem => ({
  item_id: `i-${title}`, holding_id: 'h1', bib_record_id: `r-${title}`, title, statement_of_responsibility: null,
  barcode: `B-${title}`, copy_number: null, enumeration: null, chronology: null, call_number: null,
  location_id: null, location_path: null, status: 'checked_out', restricted: false, not_for_loan: false,
});
const loan = (title: string, extra: Partial<LibraryLoan> = {}): LibraryLoan => ({
  loan_id: `l-${title}`, patron: null, item: item(title), loan_policy: { id: 'pol', name: 'Standard', max_renewals: 2 },
  loaned_at: '2026-12-01T10:00:00Z', loaned_by: 'Desk', due_at: '2026-12-22T04:59:00Z', due_on: '2026-12-21', due_time: null,
  overdue: false, renewals: 0, last_renewed_at: null, returned_at: null, returned_by: null, ...extra,
});

/** A promise to settle later. */
function later<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function Where() {
  return <output data-testid="where">{useLocation().search}</output>;
}

function renderDesk(search = '') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/organizations/org-1/library/loans${search}`]}>
        <Routes>
          <Route path="/organizations/:orgId/library/loans" element={<><LibraryLoansPage /><Where /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** Type it into the field that has the focus, and press Enter. */
function scan(code: string) {
  const field = document.activeElement as HTMLInputElement;
  fireEvent.change(field, { target: { value: field.value + code } });
  fireEvent.submit(field.form!);
}

const cardField = () => screen.findByLabelText('Patron’s card');
const log = (name: string) => within(screen.getByRole('list', { name })).getAllByRole('listitem').map((e) => e.textContent);

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryLoans.mockResolvedValue({ items: [], total: 0, limit: 25, offset: 0 });
  lib.getLibraryPatrons.mockResolvedValue({ items: [], total: 0, limit: 8, offset: 0 });
  lib.getLibraryDeskPatron.mockImplementation(async (_org, id) => PATRONS.find((p) => p.patron_id === id)!);
  lib.findLibraryPatronByCard.mockImplementation(async (_org, card) => {
    const found = PATRONS.find((p) => p.card_number === card);
    if (!found) throw new ApiError('No patron in this library has that card number', 404);
    return found;
  });
  lib.checkOutLibraryLoan.mockImplementation(async (_org, { barcode }) => {
    if (!barcode?.startsWith('B-')) throw new ApiError('No copy in this library has that barcode', 400);
    return loan(barcode.slice(2));
  });
});

describe('checking out', () => {
  it('starts at the card, shows whose it is, and goes on to the copies', async () => {
    const { container } = renderDesk();
    const field = await cardField();
    await waitFor(() => expect(field).toHaveFocus());
    scan('P-ada');
    expect(await screen.findByRole('heading', { level: 2, name: 'Check out to Okafor, Ada' })).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('?patron=ada');
    expect(screen.getByText('Card P-ada · Adult · Registered until Jan 5, 2027')).toBeInTheDocument();
    expect(within(screen.getByRole('list', { name: 'How they stand' })).getAllByRole('listitem').map((f) => f.textContent))
      .toEqual(['2 on loan', '1 overdue', '$4.50 owed']);
    // Said too: the focus stays on the field, which now takes copies.
    expect(screen.getByText('Okafor, Ada, 2 on loan, 1 overdue, $4.50 owed. Scan their copies.')).toHaveAttribute('role', 'status');
    expect(field).toHaveFocus();
    expect(field).toHaveValue('');
    expect(field).toHaveAccessibleName('Copy’s barcode');

    scan('B-Atlas');
    await waitFor(() => expect(log('Just checked out')).toEqual(['AtlasChecked out, due Dec 21, 2026.']));
    expect(lib.checkOutLibraryLoan).toHaveBeenCalledWith('org-1', { patron_id: 'ada', barcode: 'B-Atlas' });
    expect(field).toHaveFocus();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('sees to one scan after another, newest shown first', async () => {
    const first = later<LibraryLoan>();
    lib.checkOutLibraryLoan.mockImplementationOnce(() => first.promise);
    renderDesk('?patron=ada');
    await screen.findByRole('heading', { name: 'Check out to Okafor, Ada' });
    scan('B-Atlas');
    scan('B-Herbal');
    await waitFor(() => expect(lib.checkOutLibraryLoan).toHaveBeenCalledTimes(1));
    expect(log('Just checked out')).toEqual(['B-HerbalJust a moment…', 'B-AtlasJust a moment…']);
    // Not left for the next one with copies still to be lent.
    fireEvent.click(screen.getByRole('button', { name: 'Next patron' }));
    expect(screen.getByTestId('where')).toHaveTextContent('?patron=ada');
    first.resolve(loan('Atlas'));
    await waitFor(() => expect(log('Just checked out')).toEqual([
      'HerbalChecked out, due Dec 21, 2026.', 'AtlasChecked out, due Dec 21, 2026.',
    ]));
  });

  it('says why a copy was refused, and goes on', async () => {
    lib.checkOutLibraryLoan.mockRejectedValueOnce(new ApiError('Okafor, Ada has 2 loans under “Standard” already.', 400));
    renderDesk('?patron=ada');
    await screen.findByRole('heading', { name: 'Check out to Okafor, Ada' });
    scan('B-Atlas');
    scan('B-Herbal');
    await waitFor(() => expect(log('Just checked out')).toEqual([
      'HerbalChecked out, due Dec 21, 2026.', 'B-AtlasOkafor, Ada has 2 loans under “Standard” already.',
    ]));
  });

  it('goes on to another patron when their card is scanned, leaving nothing of the one before', async () => {
    renderDesk('?patron=ada');
    await screen.findByRole('heading', { name: 'Check out to Okafor, Ada' });
    scan('B-Atlas');
    await waitFor(() => expect(log('Just checked out')).toHaveLength(1));
    scan('P-ben');
    expect(await screen.findByRole('heading', { name: 'Check out to Lund, Ben' })).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('?patron=ben');
    expect(screen.queryByText('Atlas')).not.toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'Just checked out' })).not.toBeInTheDocument();
  });

  it('never lends a copy scanned right after a card to the patron before', async () => {
    renderDesk();
    await waitFor(async () => expect(await cardField()).toHaveFocus());
    scan('P-ada');
    scan('B-Atlas');
    scan('P-ben');
    scan('B-Herbal');
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('?patron=ben'));
    await waitFor(() => expect(log('Just checked out')).toEqual(['HerbalChecked out, due Dec 21, 2026.']));
    expect(lib.checkOutLibraryLoan.mock.calls.map(([, body]) => body).filter((b) => b.barcode?.startsWith('B-'))).toEqual([
      { patron_id: 'ada', barcode: 'B-Atlas' }, { patron_id: 'ben', barcode: 'B-Herbal' },
    ]);
  });

  it('goes back to the card for the next patron', async () => {
    renderDesk('?patron=ada');
    await screen.findByRole('heading', { name: 'Check out to Okafor, Ada' });
    fireEvent.click(screen.getByRole('button', { name: 'Next patron' }));
    await waitFor(async () => expect(await cardField()).toHaveFocus());
    expect(screen.getByTestId('where')).toHaveTextContent('');
    expect(screen.getByRole('heading', { level: 2, name: 'Check out' })).toBeInTheDocument();
    // The same patron again is said again.
    scan('P-ada');
    expect(await screen.findByText(/^Okafor, Ada, 2 on loan/)).toHaveAttribute('role', 'status');
  });

  it('finds a patron by name', async () => {
    const row = (p: LibraryDeskPatron, extra: Partial<LibraryPatronSummary> = {}) => ({
      ...p, family_name: p.display_name, given_names: null, email: null, category_id: null, registered_on: null, ...extra,
    }) as LibraryPatronSummary;
    lib.getLibraryPatrons.mockResolvedValue({
      items: [row(ADA), row(BEN, { blocked: true, card_number: null, status: 'expired' })], total: 11, limit: 8, offset: 0,
    });
    const { container } = renderDesk();
    await waitFor(async () => expect(await cardField()).toHaveFocus());
    scan(' a ');
    const list = await screen.findByRole('list', { name: 'Which patron?' });
    expect(lib.getLibraryPatrons).toHaveBeenCalledWith('org-1', { q: 'a', limit: 8 });
    expect(within(list).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'Okafor, AdaCard P-ada · Adult', 'Lund, BenNo card · Adult · Blocked · Registration ended',
    ]);
    expect(screen.getByText('11 patrons found for “a”.')).toHaveAttribute('role', 'status');
    expect(screen.getByText('The first 2 of 11. Type more of the name to find others.')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(list).getByRole('button', { name: /Lund, Ben/ }));
    expect(await screen.findByRole('heading', { name: 'Check out to Lund, Ben' })).toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'Which patron?' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Check out' }).closest('form')!.querySelector('input')).toHaveFocus();
  });

  it('says when no patron has that card or name, or why none was found', async () => {
    renderDesk();
    await waitFor(async () => expect(await cardField()).toHaveFocus());
    scan('P-9');
    expect(await screen.findByText('No patron has the card number or name “P-9”.')).toHaveAttribute('role', 'alert');
    expect(await cardField()).toBeInvalid();
    lib.findLibraryPatronByCard.mockRejectedValueOnce(new ApiError('Something went wrong', 500));
    scan('P-ada');
    expect(await screen.findByText('P-ada: Something went wrong')).toHaveAttribute('role', 'alert');
    expect(lib.getLibraryPatrons).toHaveBeenCalledTimes(1);
    scan('P-ada');
    expect(await screen.findByRole('heading', { name: 'Check out to Okafor, Ada' })).toBeInTheDocument();
    expect(screen.queryByText('P-ada: Something went wrong')).not.toBeInTheDocument();
  });

  it('finds no one by name for staff who may not see patrons', async () => {
    grant(['library.circulation.view', 'library.circulation.edit']);
    renderDesk();
    await waitFor(async () => expect(await cardField()).toHaveFocus());
    expect(await cardField()).toHaveAccessibleDescription('Scan it, or type its number.');
    scan('Okafor');
    expect(await screen.findByText('Okafor: No patron in this library has that card number')).toBeInTheDocument();
    expect(lib.getLibraryPatrons).not.toHaveBeenCalled();
    scan('P-ada');
    expect(await screen.findByRole('heading', { name: 'Check out to Okafor, Ada' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Okafor, Ada' })).not.toBeInTheDocument();
  });

  it('says before anything is lent why they can’t borrow, and what is waiting for them', async () => {
    const hold = {
      hold_id: 'h1', item: item('Field guide'), record: null, pickup_by: '2026-12-16', past_pickup: false,
    } as unknown as LibraryHold;
    lib.getLibraryDeskPatron.mockResolvedValue({
      ...ADA, blocked: true, cannot_borrow: 'Okafor, Ada is blocked, so they can’t borrow.',
      holds_ready: [hold, { ...hold, hold_id: 'h2', pickup_by: '2026-12-01', past_pickup: true }], holds_waiting: 3,
    });
    const { container } = renderDesk('?patron=ada');
    expect(await screen.findByText('Okafor, Ada is blocked, so they can’t borrow.')).toBeInTheDocument();
    expect(screen.getByText(/2 to collect, 3 on hold\. Okafor, Ada is blocked/)).toHaveAttribute('role', 'status');
    const shelf = screen.getByRole('heading', { name: 'On the hold shelf for them' }).parentElement!;
    expect(within(shelf).getAllByRole('listitem').map((h) => h.textContent)).toEqual([
      expect.stringMatching(/^Field guide.*, to collect by Dec 16, 2026$/),
      expect.stringMatching(/^Field guide.*, not collected by Dec 1, 2026$/),
    ]);
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('says when the patron could not be loaded', async () => {
    lib.getLibraryDeskPatron.mockRejectedValue(new ApiError('Patron not found', 404));
    renderDesk('?patron=gone');
    expect(await screen.findByText('Could not load the patron: Patron not found')).toHaveAttribute('role', 'alert');
  });
});

describe('checking in', () => {
  const scanBack = (code: string) => {
    within(screen.getByRole('form', { name: 'Check in' })).getByLabelText('Copy’s barcode').focus();
    scan(code);
  };

  it('lists each copy that comes back, and what to do about it', async () => {
    const back = { returned_at: '2026-12-25T12:00:00Z' };
    lib.checkInLibraryCopy
      .mockResolvedValueOnce(loan('Atlas', { returned_at: '2026-12-08T12:00:00Z' }))
      .mockRejectedValueOnce(new ApiError('This copy isn’t on loan', 400))
      .mockResolvedValueOnce(loan('Herbal', {
        ...back, charged: { amount: '1.25', units: 5, unit: 'day', currency: 'GBP', charge_id: 'c1' },
      }))
      .mockResolvedValueOnce(loan('Psalter', {
        ...back, lost_at: '2026-10-01T15:00:00Z',
        found: {
          in_time: false, no_longer_owed: '0.00', refund_due: '0.00', currency: 'USD',
          kept: [{ charge_id: 'c1', kind: 'lost', kind_label: 'Lost copy', amount: '20.00', currency: 'USD' }],
        },
      }));
    const { container } = renderDesk('?patron=ada');
    await screen.findByRole('heading', { name: 'Check out to Okafor, Ada' });
    scanBack(' B-Atlas ');
    scan('B-Shelf');
    scan('B-Herbal');
    scan('B-Psalter');
    await waitFor(() => expect(log('Just checked in')).toEqual([
      'PsalterFound, and checked in.Psalter had been declared lost, too long ago for a refund: the charges for it stand.',
      'HerbalChecked in. It was overdue.Fined £1.25 for 5 days overdue.',
      'B-ShelfThis copy isn’t on loan',
      'AtlasChecked in.',
    ]));
    expect(lib.checkInLibraryCopy.mock.calls.map(([, body]) => body)).toEqual([
      { barcode: 'B-Atlas' }, { barcode: 'B-Shelf' }, { barcode: 'B-Herbal' }, { barcode: 'B-Psalter' },
    ]);
    // The patron being lent to is still there.
    expect(screen.getByRole('heading', { name: 'Check out to Okafor, Ada' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('keeps what was scanned last, and not all day’s', async () => {
    lib.checkInLibraryCopy.mockImplementation(async (_org, { barcode }) => loan(barcode!.slice(2), { returned_at: '2026-12-08T12:00:00Z' }));
    renderDesk();
    await cardField();
    scanBack('B-1');
    for (let n = 2; n <= 10; n += 1) scan(`B-${n}`);
    await waitFor(() => expect(lib.checkInLibraryCopy).toHaveBeenCalledTimes(10));
    await waitFor(() => expect(log('Just checked in')).toEqual([10, 9, 8, 7, 6, 5, 4, 3].map((n) => `${n}Checked in.`)));
  });
});
