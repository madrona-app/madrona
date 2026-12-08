import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryLoansPage from '../../pages/library/LibraryLoansPage';
import PatronLoans from '../../components/library/PatronLoans';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { LibraryDeskPatron, LibraryLoan, LibraryRequestItem } from '../../lib/api/library';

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
    declareLibraryLoanLost: vi.fn(),
    getLibraryDeskPatron: vi.fn(),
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
  loaned_at: '2026-12-01T10:00:00Z', loaned_by: 'Desk', due_at: '2026-12-22T04:59:00Z', due_on: '2026-12-21',
  due_time: null, overdue: false, renewals: 0,
  last_renewed_at: null, returned_at: null, returned_by: null, ...extra,
});

const LATE = loan('l1', { item: item('Herbal', { enumeration: 'v.2' }), overdue: true, due_at: '2026-11-20T04:59:00Z', due_on: '2026-11-19', renewals: 1 });
const OUT = loan('l2', { patron: { patron_id: 'p2', display_name: 'Lund, Ben', card_number: null, expires_on: null, status: 'current', blocked: true } });

const ADA: LibraryDeskPatron = {
  patron_id: 'p1', display_name: 'Okafor, Ada', card_number: 'P-1', expires_on: null, status: 'current', blocked: false,
  category_name: 'Adult', cannot_borrow: null, on_loan: 1, overdue: 0, owed: '0.00', currency: 'USD', holds_ready: [], holds_waiting: 0,
};

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/loans" element={<LibraryLoansPage />} />
          <Route path="/organizations/:orgId/library/patrons/:patronId" element={<PatronLoans orgId="org-1" patronId="p1" />} />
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
  lib.getLibraryDeskPatron.mockResolvedValue(ADA);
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
    expect(within(herbal).getAllByRole('button').map((b) => b.textContent)).toEqual(['Renew', 'Check in', 'Declare lost']);
    const atlas = within(table).getByRole('rowheader', { name: /Atlas/ }).closest('tr')!;
    expect(atlas).toHaveTextContent('Blocked: can\'t renew');
    expect(atlas).not.toHaveTextContent('Overdue');
    expect(screen.getByRole('link', { name: 'Circulation rules' })).toHaveAttribute('href', '/organizations/org-1/library/circulation-rules');
    expect(screen.getByRole('link', { name: 'Statistics' })).toHaveAttribute('href', '/organizations/org-1/library/loans/statistics');
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'overdue' } });
    fireEvent.change(screen.getByLabelText('Search loans'), { target: { value: ' lund ' } });
    await waitFor(() => expect(lib.getLibraryLoans).toHaveBeenLastCalledWith('org-1', expect.objectContaining({
      status: 'overdue', q: 'lund', offset: 0,
    })));
  });

  it('lists only the loans of the patron being lent to', async () => {
    renderAt('/organizations/org-1/library/loans?patron=p1');
    expect(await screen.findByRole('heading', { level: 2, name: 'Okafor, Ada: loans' })).toBeInTheDocument();
    expect(lib.getLibraryLoans).toHaveBeenCalledWith('org-1', expect.objectContaining({ patron_id: 'p1' }));
    const table = await screen.findByRole('table');
    expect(within(table).queryByRole('columnheader', { name: 'Patron' })).not.toBeInTheDocument();
  });

  it('says what an overdue loan would be fined, and what was fined at renewal', async () => {
    lib.getLibraryLoans.mockResolvedValue({
      items: [{ ...LATE, fine_so_far: { amount: '0.75', units: 3, unit: 'day', currency: 'GBP', charge_id: null } }, OUT],
      total: 2, limit: 25, offset: 0,
    });
    lib.renewLibraryLoan.mockResolvedValueOnce({
      ...LATE, overdue: false, due_on: '2026-12-21',
      charged: { amount: '0.50', units: 2, unit: 'day', currency: 'GBP', charge_id: 'c2' },
    });
    renderAt('/organizations/org-1/library/loans');
    const table = await screen.findByRole('table');
    expect(within(table).getByText('£0.75 if back now (3 days)')).toBeInTheDocument();
    fireEvent.click(within(table).getByRole('button', { name: 'Renew Herbal, v.2' }));
    expect(await screen.findByText('Renewed: Herbal, v.2, due Dec 21, 2026. Fined £0.50 for 2 days overdue.')).toBeInTheDocument();
  });

  it('gives the time a loan of hours is due', async () => {
    lib.getLibraryLoans.mockResolvedValue({ items: [loan('l6', { due_time: '15:00' })], total: 1, limit: 25, offset: 0 });
    renderAt('/organizations/org-1/library/loans');
    expect(within(await screen.findByRole('table')).getByText('Dec 21, 2026 at 3:00 PM')).toBeInTheDocument();
  });

  it('renews and checks in from the list, and says why a renewal was refused', async () => {
    lib.renewLibraryLoan.mockRejectedValueOnce(new Error('This loan has been renewed 2 times, the most “Standard” allows.'));
    lib.checkInLibraryLoan.mockResolvedValue({ ...OUT, returned_at: '2026-12-01T12:00:00Z' });
    renderAt('/organizations/org-1/library/loans');
    const table = await screen.findByRole('table');
    fireEvent.click(within(table).getByRole('button', { name: 'Renew Herbal, v.2' }));
    expect(await screen.findByText(/the most “Standard” allows/)).toHaveAttribute('role', 'alert');
    fireEvent.click(within(table).getByRole('button', { name: 'Check in Atlas' }));
    await waitFor(() => expect(lib.checkInLibraryLoan).toHaveBeenCalledWith('org-1', 'l2'));
    expect(await screen.findByText('Atlas: Checked in.')).toHaveAttribute('role', 'status');
    expect(screen.queryByText(/the most “Standard” allows/)).not.toBeInTheDocument();
  });

  it('shows loans, without lending, to someone who may only look', async () => {
    grant(['library.circulation.view']);
    renderAt('/organizations/org-1/library/loans');
    const table = await screen.findByRole('table');
    expect(screen.queryByRole('form')).not.toBeInTheDocument();
    expect(within(table).queryByRole('button')).not.toBeInTheDocument();
    expect(within(table).queryByRole('link', { name: 'Okafor, Ada' })).not.toBeInTheDocument();
  });

  it('declares a loan lost, saying first what it will charge', async () => {
    const fees = {
      for_copy: '35.00', from_copy: true, processing: '5.00', refunds_copy: true, refunds_processing: false,
      refund_days: 30, currency: 'USD',
    };
    const late = { ...LATE, lost_fees: fees, fine_so_far: { amount: '1.00', units: 4, unit: 'day' as const, currency: 'USD', charge_id: null } };
    lib.getLibraryLoans.mockResolvedValue({ items: [late], total: 1, limit: 25, offset: 0 });
    lib.declareLibraryLoanLost.mockResolvedValue({
      ...late, returned_at: '2026-12-08T15:00:00Z', lost_at: '2026-12-08T15:00:00Z', lost_fees: null, overdue: false,
      charged: { amount: '1.00', units: 4, unit: 'day', currency: 'USD', charge_id: 'c0' },
      charged_lost: [
        { charge_id: 'c1', kind: 'lost', kind_label: 'Lost copy', amount: '35.00', currency: 'USD' },
        { charge_id: 'c2', kind: 'lost_processing', kind_label: 'Processing fee', amount: '5.00', currency: 'USD' },
      ],
    });
    const { container } = renderAt('/organizations/org-1/library/loans');
    fireEvent.click(await screen.findByRole('button', { name: 'Declare Herbal, v.2 lost' }));
    const dialog = await screen.findByRole('dialog', { name: 'Declare Herbal, v.2 lost?' });
    expect(dialog).toHaveTextContent('The loan ends and the copy is marked lost.');
    expect(dialog).toHaveTextContent('Okafor, Ada is fined $1.00 for it being 4 days overdue.');
    expect(within(dialog).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      '$35.00 for the copy (its replacement cost)', '$5.00 for processing',
    ]);
    expect(dialog).toHaveTextContent('If it comes back within 30 days, the charge for the copy is refunded.');
    expect(lib.declareLibraryLoanLost).not.toHaveBeenCalled();
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Declare lost' }));
    await waitFor(() => expect(lib.declareLibraryLoanLost).toHaveBeenCalledWith('org-1', 'l1'));
    // Shown to the desk, and said to a screen reader.
    expect(await screen.findByText(
      'Declared lost: Herbal, v.2, lent to Okafor, Ada. Fined $1.00 for 4 days overdue. Charged $35.00 for the lost copy and $5.00 processing.',
    )).toHaveAttribute('role', 'status');
  });

  it('says a lost loan charges nothing when its policy charges nothing', async () => {
    lib.getLibraryLoans.mockResolvedValue({ items: [OUT], total: 1, limit: 25, offset: 0 });
    renderAt('/organizations/org-1/library/loans');
    fireEvent.click(await screen.findByRole('button', { name: 'Declare Atlas lost' }));
    expect(await screen.findByRole('dialog', { name: 'Declare Atlas lost?' }))
      .toHaveTextContent('Its fine policy charges nothing for a lost copy.');
  });

  it('lists lost loans, and says what was refunded when one comes back', async () => {
    const lost = loan('l3', {
      item: item('Canal letters'), returned_at: '2026-12-02T15:00:00Z', lost_at: '2026-12-02T15:00:00Z', due_at: '2026-11-25T04:59:00Z',
    });
    lib.getLibraryLoans.mockImplementation(async (_org, params) => {
      const items = params?.status === 'lost' ? [lost] : [];
      return { items, total: items.length, limit: params?.limit ?? 25, offset: 0 };
    });
    lib.checkInLibraryLoan.mockResolvedValue({
      ...lost, found_at: '2026-12-09T15:00:00Z',
      found: {
        in_time: true, no_longer_owed: '20.00', refund_due: '15.00', currency: 'USD',
        kept: [{ charge_id: 'c2', kind: 'lost_processing', kind_label: 'Processing fee', amount: '5.00', currency: 'USD' }],
      },
    });
    renderAt('/organizations/org-1/library/loans');
    fireEvent.change(await screen.findByLabelText('Show'), { target: { value: 'lost' } });
    const table = await screen.findByRole('table');
    expect(within(table).getByRole('columnheader', { name: 'Declared lost' })).toBeInTheDocument();
    const row = within(table).getByRole('rowheader', { name: /Canal letters/ }).closest('tr')!;
    expect(within(row).getAllByRole('button').map((b) => b.textContent)).toEqual(['It came back']);
    fireEvent.click(within(row).getByRole('button', { name: 'Canal letters came back: check it in' }));
    await waitFor(() => expect(lib.checkInLibraryLoan).toHaveBeenCalledWith('org-1', 'l3'));
    expect(await screen.findByText(
      'Canal letters: Found, and checked in. Canal letters had been declared lost. $20.00 is no longer owed. $15.00 they paid is owed back to them: give it back from their charges. The processing fee stands.',
    )).toBeInTheDocument();
  });

  it('says when an overdue loan will be counted as lost, and which were counted automatically', async () => {
    // Days far off, so that the test doesn't depend on today.
    const late = { ...LATE, lost_on: '2099-12-20' };
    const out = { ...OUT, lost_on: '2100-01-21' };
    const aged = loan('l5', {
      item: item('Pamphlets'), returned_at: '2026-12-03T10:05:00Z', lost_at: '2026-12-03T10:05:00Z',
      due_at: '2026-11-02T04:59:00Z', lost_automatically: true,
    });
    lib.getLibraryLoans.mockImplementation(async (_org, params) => {
      const items = params?.status === 'lost' ? [aged] : params?.status === 'all' ? [late, out, aged] : [late, out];
      return { items, total: items.length, limit: params?.limit ?? 25, offset: 0 };
    });
    renderAt('/organizations/org-1/library/loans');
    const table = await screen.findByRole('table');
    const lateRow = within(table).getByRole('rowheader', { name: /Herbal/ }).closest('tr')!;
    expect(lateRow).toHaveTextContent(/Counted as lost on Dec 20, 2099 if it isn.t back\./);
    // Not yet overdue: nothing said.
    const outRow = within(table).getAllByRole('rowheader', { name: /Atlas/ })[0].closest('tr')!;
    expect(outRow).not.toHaveTextContent('Counted as lost');
    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'lost' } });
    const lostRow = (await screen.findByRole('rowheader', { name: /Pamphlets/ })).closest('tr')!;
    expect(lostRow).toHaveTextContent('Automatically');
    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'all' } });
    await waitFor(() => expect(screen.getByRole('rowheader', { name: /Pamphlets/ }).closest('tr')!)
      .toHaveTextContent('Declared lost automatically'));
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

  it('says when a loan no longer names its patron, apart from a deleted patron', async () => {
    lib.getLibraryLoans.mockResolvedValue({
      items: [
        loan('l8', { item: item('Atlas'), patron: null, anonymized: true, returned_at: '2026-12-01T10:00:00Z' }),
        loan('l9', { item: item('Herbal'), patron: null, returned_at: '2026-12-01T10:00:00Z' }),
      ],
      total: 2, limit: 25, offset: 0,
    });
    renderAt('/organizations/org-1/library/loans');
    const table = await screen.findByRole('table');
    expect(within(table).getByRole('rowheader', { name: /Atlas/ }).closest('tr')).toHaveTextContent('Patron not kept');
    expect(within(table).getByRole('rowheader', { name: /Herbal/ }).closest('tr')).toHaveTextContent('A deleted patron');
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
  it('lists what the patron has out, overdue marked', async () => {
    // Shown inside the patron workspace's "On loan" section, which gives it its heading.
    const { container } = renderAt('/organizations/org-1/library/patrons/p1');
    expect(screen.queryByRole('heading')).not.toBeInTheDocument();
    const section = container;
    expect(await within(section).findByText('1 overdue')).toBeInTheDocument();
    const items = within(section).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('Herbal, v.2Overdue: was due Nov 19, 2026');
    expect(items[1]).toHaveTextContent('AtlasDue Dec 21, 2026');
    expect(lib.getLibraryLoans).toHaveBeenCalledWith('org-1', { status: 'open', patron_id: 'p1', limit: 20 });
  });

  it('says when nothing is on loan', async () => {
    lib.getLibraryLoans.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 });
    renderAt('/organizations/org-1/library/patrons/p1');
    expect(await screen.findByText('Nothing on loan.')).toBeInTheDocument();
  });
});
