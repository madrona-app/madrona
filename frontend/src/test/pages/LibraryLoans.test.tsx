import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryLoansPage from '../../pages/library/LibraryLoansPage';
import PatronLoans from '../../components/library/PatronLoans';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { LibraryLoan, LibraryPatron, LibraryRequestItem } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryLoans: vi.fn(),
    checkOutLibraryLoan: vi.fn(),
    checkInLibraryCopy: vi.fn(),
    checkInLibraryLoan: vi.fn(),
    renewLibraryLoan: vi.fn(),
    getLibraryPatron: vi.fn(),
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
  location_id: null, location_path: null, status: 'checked_out', restricted: false, not_for_loan: false, ...extra,
});

const loan = (id: string, extra: Partial<LibraryLoan> = {}): LibraryLoan => ({
  loan_id: id,
  patron: { patron_id: 'p1', display_name: 'Okafor, Ada', card_number: 'P-1', expires_on: null, status: 'current', blocked: false },
  item: item('Atlas'), loan_policy: { id: 'pol', name: 'Standard', max_renewals: 2 },
  loaned_at: '2026-12-01T10:00:00Z', loaned_by: 'Desk', due_at: '2026-12-22T04:59:00Z', overdue: false, renewals: 0,
  last_renewed_at: null, returned_at: null, returned_by: null, ...extra,
});

const LATE = loan('l1', { item: item('Herbal', { enumeration: 'v.2' }), overdue: true, due_at: '2026-11-20T04:59:00Z', renewals: 1 });
const OUT = loan('l2', { patron: { patron_id: 'p2', display_name: 'Lund, Ben', card_number: null, expires_on: null, status: 'current', blocked: true } });

const JANE: LibraryPatron = {
  patron_id: 'p1', card_number: 'P-1', family_name: 'Okafor', given_names: 'Ada', display_name: 'Okafor, Ada',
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
          <Route path="/organizations/:orgId/library/loans" element={<LibraryLoansPage />} />
          <Route path="/organizations/:orgId/library/patrons/:patronId" element={<PatronLoans orgId="org-1" patronId="p1" canLend />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryLoans.mockImplementation(async (_org, params) => {
    const items = params?.status === 'overdue' ? [LATE] : params?.status === 'returned' ? [] : [LATE, OUT];
    return { items: params?.limit === 1 ? items.slice(0, 1) : items, total: items.length, limit: params?.limit ?? 25, offset: 0 };
  });
  lib.getLibraryPatron.mockResolvedValue(JANE);
});

describe('LibraryLoansPage', () => {
  it('shows the loans, overdue first, with renewals and actions', async () => {
    const { container } = renderAt('/organizations/org-1/library/loans');
    expect(await screen.findByText('2 on loan · 1 overdue')).toBeInTheDocument();
    const table = await screen.findByRole('table');
    const herbal = within(table).getByRole('rowheader', { name: /Herbal, v\.2/ }).closest('tr')!;
    expect(herbal).toHaveTextContent('Overdue');
    expect(herbal).toHaveTextContent('1 of 2');
    expect(within(herbal).getByRole('link', { name: 'Okafor, Ada' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/p1');
    expect(within(herbal).getAllByRole('button').map((b) => b.textContent)).toEqual(['Renew', 'Check in']);
    const atlas = within(table).getByRole('rowheader', { name: /Atlas/ }).closest('tr')!;
    expect(atlas).toHaveTextContent('Blocked: can\'t renew');
    expect(atlas).not.toHaveTextContent('Overdue');
    expect(screen.getByRole('link', { name: 'Circulation rules' })).toHaveAttribute('href', '/organizations/org-1/library/circulation-rules');
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'overdue' } });
    fireEvent.change(screen.getByLabelText('Search loans'), { target: { value: ' lund ' } });
    await waitFor(() => expect(lib.getLibraryLoans).toHaveBeenLastCalledWith('org-1', expect.objectContaining({
      status: 'overdue', q: 'lund', offset: 0,
    })));
  });

  it('checks a copy out by card and barcode, keeping the card for the next copy', async () => {
    lib.checkOutLibraryLoan.mockRejectedValueOnce(new Error('Okafor, Ada has 2 loans under “Standard” already, the most it allows.'));
    lib.checkOutLibraryLoan.mockResolvedValueOnce(loan('l3', { item: item('Psalter') }));
    renderAt('/organizations/org-1/library/loans');
    const form = await screen.findByRole('form', { name: 'Check out' });
    fireEvent.click(within(form).getByRole('button', { name: 'Check out' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the patron’s card number.');
    fireEvent.change(within(form).getByLabelText('Card number'), { target: { value: ' P-1 ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Check out' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the copy’s barcode.');
    fireEvent.change(within(form).getByLabelText('Barcode'), { target: { value: 'B-1' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Check out' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('the most it allows');
    fireEvent.click(within(form).getByRole('button', { name: 'Check out' }));
    await waitFor(() => expect(lib.checkOutLibraryLoan).toHaveBeenLastCalledWith('org-1', { card_number: 'P-1', barcode: 'B-1' }));
    expect(await screen.findByText(/Checked out: Psalter, to Okafor, Ada, due/)).toBeInTheDocument();
    expect(within(form).getByLabelText('Card number')).toHaveValue(' P-1 ');
    expect(within(form).getByLabelText('Barcode')).toHaveValue('');
    expect(within(form).getByLabelText('Barcode')).toHaveFocus();
    fireEvent.click(within(form).getByRole('button', { name: 'Next patron' }));
    expect(within(form).getByLabelText('Card number')).toHaveValue('');
  });

  it('lends to the patron chosen on their page, and lists only theirs', async () => {
    lib.getLibraryPatron.mockResolvedValue({ ...JANE, blocked: true });
    lib.checkOutLibraryLoan.mockResolvedValue(loan('l4'));
    renderAt('/organizations/org-1/library/loans?patron=p1');
    const form = await screen.findByRole('form', { name: 'Check out to Okafor, Ada' });
    expect(within(form).queryByLabelText('Card number')).not.toBeInTheDocument();
    expect(form).toHaveTextContent('is blocked, so they can\'t borrow');
    await waitFor(() => expect(lib.getLibraryLoans).toHaveBeenCalledWith('org-1', expect.objectContaining({ patron_id: 'p1' })));
    fireEvent.change(within(form).getByLabelText('Barcode'), { target: { value: 'B-9' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Check out' }));
    await waitFor(() => expect(lib.checkOutLibraryLoan).toHaveBeenCalledWith('org-1', { patron_id: 'p1', barcode: 'B-9' }));
  });

  it('checks a copy in by barcode, and says when it was overdue', async () => {
    lib.checkInLibraryCopy.mockRejectedValueOnce(new Error('This copy isn\'t on loan'));
    lib.checkInLibraryCopy.mockResolvedValueOnce({ ...LATE, overdue: false, returned_at: '2026-12-01T12:00:00Z' });
    renderAt('/organizations/org-1/library/loans');
    const form = await screen.findByRole('form', { name: 'Check in' });
    fireEvent.change(within(form).getByLabelText('Barcode'), { target: { value: ' B-Herbal ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Check in' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('isn\'t on loan');
    fireEvent.click(within(form).getByRole('button', { name: 'Check in' }));
    await waitFor(() => expect(lib.checkInLibraryCopy).toHaveBeenLastCalledWith('org-1', { barcode: 'B-Herbal' }));
    expect(await screen.findByText('Checked in: Herbal, v.2 (it was overdue).')).toBeInTheDocument();
  });

  it('says what an overdue loan would be fined, and what was fined at check-in and renewal', async () => {
    lib.getLibraryLoans.mockResolvedValue({
      items: [{ ...LATE, fine_so_far: { amount: '0.75', units: 3, unit: 'day', currency: 'GBP', charge_id: null } }, OUT],
      total: 2, limit: 25, offset: 0,
    });
    lib.checkInLibraryCopy.mockResolvedValueOnce({
      ...LATE, overdue: false, returned_at: '2026-12-01T12:00:00Z',
      charged: { amount: '1.25', units: 5, unit: 'day', currency: 'GBP', charge_id: 'c1' },
    });
    lib.renewLibraryLoan.mockResolvedValueOnce({
      ...LATE, overdue: false, due_at: '2026-12-22T04:59:00Z',
      charged: { amount: '0.50', units: 2, unit: 'day', currency: 'GBP', charge_id: 'c2' },
    });
    renderAt('/organizations/org-1/library/loans');
    const table = await screen.findByRole('table');
    expect(within(table).getByText('£0.75 if back now (3 days)')).toBeInTheDocument();
    const form = screen.getByRole('form', { name: 'Check in' });
    fireEvent.change(within(form).getByLabelText('Barcode'), { target: { value: 'B-Herbal' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Check in' }));
    expect(await screen.findByText('Fined £1.25 for 5 days overdue.')).toBeInTheDocument();
    fireEvent.click(within(table).getByRole('button', { name: 'Renew Herbal, v.2' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(/Renewed: Herbal, v\.2, due .*\. Fined £0\.50 for 2 days overdue\./));
  });

  it('renews and checks in from the list, and says why a renewal was refused', async () => {
    lib.renewLibraryLoan.mockRejectedValueOnce(new Error('This loan has been renewed 2 times, the most “Standard” allows.'));
    lib.checkInLibraryLoan.mockResolvedValue({ ...OUT, returned_at: '2026-12-01T12:00:00Z' });
    renderAt('/organizations/org-1/library/loans');
    const table = await screen.findByRole('table');
    fireEvent.click(within(table).getByRole('button', { name: 'Renew Herbal, v.2' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('the most “Standard” allows');
    fireEvent.click(within(table).getByRole('button', { name: 'Check in Atlas' }));
    await waitFor(() => expect(lib.checkInLibraryLoan).toHaveBeenCalledWith('org-1', 'l2'));
    expect(await screen.findByText('Checked in: Atlas.')).toBeInTheDocument();
  });

  it('shows loans, without lending, to someone who may only look', async () => {
    grant(['library.circulation.view']);
    renderAt('/organizations/org-1/library/loans');
    const table = await screen.findByRole('table');
    expect(screen.queryByRole('form')).not.toBeInTheDocument();
    expect(within(table).queryByRole('button')).not.toBeInTheDocument();
    expect(within(table).queryByRole('link', { name: 'Okafor, Ada' })).not.toBeInTheDocument();
  });

  it('names the self-check machine a loan was made or ended at', async () => {
    lib.getLibraryLoans.mockResolvedValue({
      items: [
        loan('l7', { loaned_by: null, lent_at_self_check: 'Front door' }),
        loan('l8', {
          item: item('Herbal'), returned_at: '2026-12-05T15:00:00Z', returned_at_self_check: 'Returns chute',
          lent_at_self_check: null,
        }),
      ],
      total: 2, limit: 20, offset: 0,
    });
    renderAt('/organizations/org-1/library/loans');
    const rows = within(await screen.findByRole('table')).getAllByRole('row');
    expect(rows[1]).toHaveTextContent('Lent at Front door');
    expect(rows[2]).toHaveTextContent('Checked in at Returns chute');
    expect(rows[2]).not.toHaveTextContent('Lent at');
  });

  it('says when nothing is overdue, and why loans could not load', async () => {
    renderAt('/organizations/org-1/library/loans');
    fireEvent.change(await screen.findByLabelText('Show'), { target: { value: 'returned' } });
    expect(await screen.findByRole('heading', { name: 'No loans' })).toBeInTheDocument();
    lib.getLibraryLoans.mockRejectedValue(new Error('Permission denied'));
    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'all' } });
    expect(await screen.findByText(/Could not load loans: Permission denied/)).toBeInTheDocument();
  });
});

describe('PatronLoans', () => {
  it('lists what the patron has out, overdue marked, and links to lend more', async () => {
    // Shown inside the patron workspace's "On loan" section, which gives it its heading.
    const { container } = renderAt('/organizations/org-1/library/patrons/p1');
    expect(screen.queryByRole('heading')).not.toBeInTheDocument();
    const section = container;
    expect(await within(section).findByText('1 overdue')).toBeInTheDocument();
    const items = within(section).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent(/Herbal, v\.2Overdue: was due/);
    expect(items[1]).toHaveTextContent(/AtlasDue/);
    expect(within(section).getByRole('link', { name: 'Check out to this patron' })).toHaveAttribute('href', '/organizations/org-1/library/loans?patron=p1');
    expect(lib.getLibraryLoans).toHaveBeenCalledWith('org-1', { status: 'open', patron_id: 'p1', limit: 20 });
  });

  it('says when nothing is on loan', async () => {
    lib.getLibraryLoans.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 });
    renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByText('Nothing on loan.')).toBeInTheDocument();
  });
});
