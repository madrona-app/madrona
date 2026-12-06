import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryFinesPage from '../../pages/library/LibraryFinesPage';
import LibrarySettingsPage from '../../pages/library/LibrarySettingsPage';
import PatronCharges from '../../components/library/PatronCharges';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import {
  batchSummary, chargeName, fineSoFarText, finedText, formatMoney, foundText, lostChargedText, lostFeesLines,
  lostRefundText, overdueText, parseMoney, refundSummary, setOffSummary,
} from '../../components/library/fineText';
import type {
  LibraryCharge, LibraryChargeList, LibrarySettings, LibraryTransactionList,
} from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryCharges: vi.fn(),
    addLibraryCharge: vi.fn(),
    payLibraryCharges: vi.fn(),
    waiveLibraryCharges: vi.fn(),
    refundLibraryCharges: vi.fn(),
    setOffLibraryCharges: vi.fn(),
    cancelLibraryCharge: vi.fn(),
    getLibraryTransactions: vi.fn(),
    getLibraryPatron: vi.fn(),
    getLibrarySettings: vi.fn(),
    getLibraryConnections: vi.fn(),
    getLibraryCovers: vi.fn(),
    startLibraryCoverRun: vi.fn(),
    updateLibrarySettings: vi.fn(),
    getLibraryNoticeTexts: vi.fn(),
  };
});

const lib = vi.mocked(libraryApi);
const COVERS: libraryApi.LibraryCovers = { enabled: true, source: 'Open Library', per_run: 300, with_isbn: 120, with_cover: 80, to_check: 30 };
const CONNECTIONS: libraryApi.LibraryConnections = {
  catalog_public: true, catalog_url: 'https://lib.example.org/c/town/library',
  oai_pmh_url: 'https://lib.example.org/api/discover/town/library/oai',
  sru_url: 'https://lib.example.org/api/discover/town/library/sru',
  z3950: { address: null, port: 210, database: 'town' },
};
const perms = vi.mocked(usePermissionsHook.usePermissions);

function grant(keys: string[] | 'all') {
  perms.mockReturnValue({
    hasPermission: vi.fn((k: string) => keys === 'all' || keys.includes(k)),
    hasAnyPermission: vi.fn().mockReturnValue(true),
    hasAllPermissions: vi.fn().mockReturnValue(true),
  } as never);
}

const ADA = { patron_id: 'p1', display_name: 'Okafor, Ada', card_number: 'P-1', expires_on: null, status: 'current' as const, blocked: false };

const charge = (id: string, extra: Partial<LibraryCharge> = {}): LibraryCharge => ({
  charge_id: id, kind: 'overdue', kind_label: 'Overdue fine', description: '5 days overdue', patron: ADA,
  loan_id: 'l1', item_id: 'i1', barcode: 'G-1', bib_record_id: 'r1', title: 'Field guide', item_label: 'copy 1',
  amount: '1.25', outstanding: '1.25', paid: '0.00', waived: '0.00', cancelled: '0.00', status: 'owed',
  due_at: '2026-11-26T04:59:00Z', overdue_until: '2026-12-01T15:00:00Z', overdue_units: 5, overdue_unit: 'day',
  created_at: '2026-12-01T15:00:00Z', created_by: 'Desk', actions: [], ...extra,
});
const FINE = charge('c1');
const CARD = charge('c2', {
  kind: 'manual', kind_label: 'Charge', description: 'Replacement card', loan_id: null, item_id: null, barcode: null,
  bib_record_id: null, title: null, item_label: null, amount: '3.00', outstanding: '2.25', paid: '0.75',
  due_at: null, overdue_until: null, overdue_units: null, overdue_unit: null, created_at: '2026-12-01T16:00:00Z',
  actions: [{
    action_id: 'a1', kind: 'payment', kind_label: 'Paid', amount: '0.75', method: 'cash', method_label: 'Cash',
    reference: 'R-17', note: null, batch_id: 'b1', created_at: '2026-12-01T16:05:00Z', created_by: 'Desk',
  }],
});

// A lost copy that came back: £10.00 paid, £2.00 waived, the rest no longer owed; £8.00 owed back.
const LOST = charge('c3', {
  kind: 'lost', kind_label: 'Lost copy', description: 'Replacement cost', amount: '20.00', outstanding: '0.00',
  paid: '8.00', waived: '2.00', found: '10.00', refund_due: '8.00', refunded: '0.00', status: 'settled',
  due_at: null, overdue_until: null, overdue_units: null, overdue_unit: null, created_at: '2026-12-02T15:00:00Z',
  actions: [
    { action_id: 'a2', kind: 'payment', kind_label: 'Paid', amount: '8.00', method: 'card', method_label: 'Card',
      reference: null, note: null, batch_id: 'b2', created_at: '2026-12-03T10:00:00Z', created_by: 'Desk' },
    { action_id: 'a3', kind: 'found', kind_label: 'Copy came back', amount: '10.00', method: null, method_label: null,
      reference: null, note: null, batch_id: 'b3', created_at: '2026-12-05T10:00:00Z', created_by: 'Desk' },
  ],
});

const LIST: LibraryChargeList = {
  items: [FINE, CARD], total: 2, limit: 50, offset: 0, currency: 'GBP', outstanding_total: '3.50', balance: '3.50',
  fines_limit: '3.00',
};

const TAKINGS: LibraryTransactionList = {
  items: [{
    action_id: 'a1', kind: 'payment', kind_label: 'Paid', amount: '0.75', method: 'cash', method_label: 'Cash',
    reference: 'R-17', note: null, batch_id: 'b1', created_at: '2026-12-01T16:05:00Z', created_by: 'Desk',
    charge_id: 'c2', charge_kind: 'manual', charge_label: 'Charge', charge_description: 'Replacement card', title: null,
    patron: ADA,
  }],
  total: 1, limit: 25, offset: 0, currency: 'GBP', start: '2026-12-01', end: '2026-12-01',
  totals: {
    payments: '0.75', waivers: '0.50', cancellations: '0.00', charged: '4.25',
    by_method: { cash: '0.75', card: '0.00', cheque: '0.00', other: '0.00' },
  },
};

const SETTINGS: LibrarySettings = {
  marc_org_code: null, catalog_accounts_enabled: false, catalog_pins_enabled: false, catalog_renewals_enabled: false, catalog_holds_enabled: false,
  catalog_requests_enabled: false, catalog_requests_note: null, hold_pickup_days: 7,
  notices_hold_ready: false, notices_due_soon_days: null, notices_overdue_days: [], notices_footer: null,
  currency: 'USD', fines_limit: null, anonymize_after_days: 0,
};

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/fines" element={<LibraryFinesPage />} />
          <Route path="/organizations/:orgId/library/settings" element={<LibrarySettingsPage />} />
          <Route path="/patron" element={<PatronCharges orgId="org-1" patronId="p1" canEdit canManage />} />
          <Route path="/patron-desk" element={<PatronCharges orgId="org-1" patronId="p1" canEdit canManage={false} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryNoticeTexts.mockResolvedValue({ items: [], placeholders: {} });
  lib.getLibraryCharges.mockResolvedValue(LIST);
  lib.getLibraryTransactions.mockResolvedValue(TAKINGS);
  lib.getLibrarySettings.mockResolvedValue(SETTINGS);
  lib.getLibraryConnections.mockResolvedValue(CONNECTIONS);
  lib.getLibraryCovers.mockResolvedValue(COVERS);
});

describe('fine text', () => {
  it('writes money and overdue time', () => {
    expect(formatMoney('1234.5', 'USD')).toBe('$1,234.50');
    expect(formatMoney('0.25', 'GBP')).toBe('£0.25');
    expect(formatMoney(null, 'GBP')).toBe('—');
    expect(overdueText(1, 'hour')).toBe('1 hour overdue');
    expect(overdueText(5, 'day')).toBe('5 days overdue');
    expect(finedText({ amount: '1.25', units: 5, unit: 'day', currency: 'GBP', charge_id: 'c1' })).toBe('Fined £1.25 for 5 days overdue.');
    expect(fineSoFarText({ amount: '0.00', units: 1, unit: 'day', currency: 'GBP', charge_id: null })).toMatch(/^No fine if back now/);
    expect(chargeName(CARD)).toBe('Charge: Replacement card');
    expect(batchSummary('payment', '2.00', '1.25', 'GBP')).toBe('Paid £2.00. They owe £1.25.');
    expect(batchSummary('waiver', '1.25', '0.00', 'GBP')).toBe('Waived £1.25. They owe nothing now.');
    expect(refundSummary('3.00', '5.00', 'GBP')).toBe('Gave back £3.00. The library owes them £5.00 more.');
    expect(refundSummary('8.00', '0.00', 'GBP')).toBe('Gave back £8.00. Nothing more is owed back.');
    expect(setOffSummary('3.50', '0.00', '4.50', 'GBP'))
      .toBe('Put £3.50 owed back towards what they owe. They owe nothing now. The library owes them £4.50 more.');
    expect(setOffSummary('2.00', '1.50', '0.00', 'GBP'))
      .toBe('Put £2.00 owed back towards what they owe. They owe £1.50. Nothing more is owed back.');
  });

  it('says what a lost copy is charged, and what came of it', () => {
    const fees = {
      for_copy: '20.00', from_copy: false, processing: '5.00', refunds_copy: true, refunds_processing: true,
      refund_days: null, currency: 'GBP',
    };
    expect(lostFeesLines(fees)).toEqual(['£20.00 for the copy', '£5.00 for processing']);
    expect(lostFeesLines({ ...fees, from_copy: true, processing: null })).toEqual(['£20.00 for the copy (its replacement cost)']);
    expect(lostRefundText(fees)).toBe('If it comes back, the charge for the copy and the processing fee are refunded.');
    expect(lostRefundText({ ...fees, refunds_processing: false, refund_days: 1 }))
      .toBe('If it comes back within 1 day, the charge for the copy is refunded.');
    expect(lostRefundText({ ...fees, refunds_copy: false, refunds_processing: false })).toBe('Nothing is refunded if it comes back.');
    expect(lostChargedText([])).toBe('Nothing was charged for it.');
    expect(lostChargedText([{ charge_id: 'c', kind: 'lost_processing', kind_label: 'Processing fee', amount: '5', currency: 'GBP' }]))
      .toBe('Charged £5.00 processing.');
    const kept = (kind: 'lost' | 'lost_processing') => ({ charge_id: kind, kind, kind_label: '', amount: '1', currency: 'GBP' });
    expect(foundText({ in_time: true, no_longer_owed: '20.00', refund_due: '0.00', kept: [], currency: 'GBP' }, 'Atlas'))
      .toBe('Atlas had been declared lost. £20.00 is no longer owed.');
    expect(foundText({ in_time: true, no_longer_owed: '0.00', refund_due: '0.00', kept: [kept('lost'), kept('lost_processing')], currency: 'GBP' }, 'Atlas'))
      .toBe('Atlas had been declared lost. The charge for the copy and the processing fee stand.');
    expect(foundText({ in_time: false, no_longer_owed: '0.00', refund_due: '0.00', kept: [kept('lost')], currency: 'GBP' }, 'Atlas'))
      .toBe('Atlas had been declared lost, too long ago for a refund: the charges for it stand.');
  });

  it('reads money typed by staff', () => {
    expect(parseMoney('2.5')).toBe('2.50');
    expect(parseMoney(' £1,234.5 ')).toBe('1234.50');
    expect(parseMoney('.75')).toBe('0.75');
    for (const bad of ['', '0', '-1', '1.005', 'abc', '1.2.3']) expect(parseMoney(bad)).toBeNull();
  });
});

describe('LibraryFinesPage', () => {
  it('lists charges with what is owed, and the takings for the day', async () => {
    const { container } = renderAt('/organizations/org-1/library/fines');
    const ledger = await within(screen.getByRole('region', { name: 'Charges' })).findByRole('table');
    const rows = within(ledger).getAllByRole('row').slice(1);
    expect(within(rows[0]).getByRole('rowheader')).toHaveTextContent('Overdue fine: 5 days overdue');
    expect(within(rows[0]).getByRole('link', { name: 'Field guide, copy 1' })).toHaveAttribute('href', '/organizations/org-1/library/r1');
    expect(within(rows[0]).getByRole('link', { name: 'Okafor, Ada' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/p1');
    expect(rows[0]).toHaveTextContent(/£1\.25.*£1\.25/);
    expect(rows[1]).toHaveTextContent(/Charge: Replacement card.*£3\.00.*£2\.25.*Paid £0\.75/);
    expect(screen.getByText('£3.50 owed on the 2 shown')).toBeInTheDocument();
    const takings = screen.getByRole('region', { name: 'Payments and waivers' });
    const paid = await within(takings).findByRole('table');
    expect(within(takings).getByText('Cash').nextSibling).toHaveTextContent('£0.75');
    expect(within(takings).getByText('Waived').nextSibling).toHaveTextContent('£0.50');
    expect(takings).toHaveTextContent('£0.75 paid in all; £4.25 charged.');
    expect(within(paid).getAllByRole('row')[1]).toHaveTextContent(/Okafor, Ada.*Paid by cash.*R-17.*Charge: Replacement card.*£0\.75/);
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('shows the charges asked for, and the payments between two days', async () => {
    renderAt('/organizations/org-1/library/fines?patron=p1');
    await within(screen.getByRole('region', { name: 'Charges' })).findByRole('table');
    expect(lib.getLibraryCharges).toHaveBeenLastCalledWith('org-1', {
      patron_id: 'p1', status: 'owed', kind: undefined, q: undefined, limit: 25, offset: 0,
    });
    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'settled' } });
    fireEvent.change(screen.getByLabelText('Charge'), { target: { value: 'manual' } });
    await waitFor(() => expect(lib.getLibraryCharges).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ status: 'settled', kind: 'manual' })));
    expect(screen.getByRole('link', { name: 'Take a payment on their page' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/p1');
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-11-01' } });
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-11-30' } });
    await waitFor(() => expect(lib.getLibraryTransactions).toHaveBeenLastCalledWith('org-1', {
      start: '2026-11-01', end: '2026-11-30', limit: 25, offset: 0,
    }));
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-10-01' } });
    expect(await screen.findByText('The last day is before the first.')).toBeInTheDocument();
  });

  it('says when nothing is owed', async () => {
    lib.getLibraryCharges.mockResolvedValue({ ...LIST, items: [], total: 0, outstanding_total: '0.00' });
    renderAt('/organizations/org-1/library/fines');
    expect(await screen.findByRole('heading', { name: 'Nothing owed' })).toBeInTheDocument();
  });

  it('shows lost copies, what is owed back, and money given back', async () => {
    lib.getLibraryCharges.mockResolvedValue({ ...LIST, items: [LOST], total: 1, outstanding_total: '0.00', refund_due_total: '8.00' });
    lib.getLibraryTransactions.mockResolvedValue({
      ...TAKINGS,
      totals: {
        ...TAKINGS.totals, found: '10.00', refunds: '3.00',
        refunds_by_method: { cash: '3.00', card: '0.00', cheque: '0.00', other: '0.00' },
      },
    });
    renderAt('/organizations/org-1/library/fines');
    const ledger = await within(screen.getByRole('region', { name: 'Charges' })).findByRole('table');
    const row = within(ledger).getAllByRole('row')[1];
    expect(row).toHaveTextContent(/Lost copy: Replacement cost.*£20\.00.*Settled.*Paid £8\.00.*Waived £2\.00.*Copy came back: £10\.00 no longer owed.*£8\.00 owed back/);
    const takings = screen.getByRole('region', { name: 'Payments and waivers' });
    await within(takings).findByRole('table');
    expect(within(takings).getByText('Lost copies back').nextSibling).toHaveTextContent('£10.00');
    expect(within(takings).getByText('Given back').nextSibling).toHaveTextContent('£3.00');
    expect(takings).toHaveTextContent('Given back: £3.00 by cash.');
    expect(screen.getByText('£0.00 owed on the 1 shown')).toBeInTheDocument();
    expect(within(takings).queryByText('Owed back, put towards charges')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'refund_due' } });
    fireEvent.change(screen.getByLabelText('Charge'), { target: { value: 'lost' } });
    await waitFor(() => expect(lib.getLibraryCharges).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ status: 'refund_due', kind: 'lost' })));
    expect(await screen.findByText('£8.00 owed back on the 1 shown')).toBeInTheDocument();
  });

  it('counts money owed back put towards charges apart from money that changed hands', async () => {
    const setOff = {
      ...TAKINGS.items[0], action_id: 'a9', amount: '3.00', method: 'set_off' as const, method_label: 'Set-off',
      reference: null, batch_id: 'b9',
    };
    lib.getLibraryTransactions.mockResolvedValue({
      ...TAKINGS,
      items: [setOff, { ...setOff, action_id: 'a10', kind: 'refund', kind_label: 'Refunded', charge_id: 'c3' }],
      total: 2,
      totals: { ...TAKINGS.totals, set_off: '3.00' },
    });
    renderAt('/organizations/org-1/library/fines');
    const takings = screen.getByRole('region', { name: 'Payments and waivers' });
    const table = await within(takings).findByRole('table');
    expect(within(takings).getByText('Owed back, put towards charges').nextSibling).toHaveTextContent('£3.00');
    expect(takings).toHaveTextContent('£0.75 paid in all; £4.25 charged. £3.00 owed back was put towards what was owed, no money changing hands.');
    const rows = within(table).getAllByRole('row');
    expect(rows[1]).toHaveTextContent('Paid by set-off');
    expect(rows[2]).toHaveTextContent('Refunded by set-off');
  });
});

describe('PatronCharges', () => {
  it('says what the library owes back, and gives it back', async () => {
    lib.getLibraryCharges.mockResolvedValue({ ...LIST, items: [LOST], total: 1, balance: '0.00', refund_due: '8.00' });
    lib.refundLibraryCharges.mockResolvedValue({ batch_id: 'b4', kind: 'refund', amount: '3.00', currency: 'GBP', charges: [], balance: '0.00', refund_due: '5.00' });
    const { container } = renderAt('/patron');
    expect(await screen.findByText(/The library owes them/)).toHaveTextContent('The library owes them £8.00 back, paid for a lost copy that came back.');
    const item = screen.getAllByRole('listitem').find((li) => li.textContent?.includes('Lost copy'))!;
    expect(item).toHaveTextContent(/Paid £8\.00 by card.*Copy came back: £10\.00 no longer owed.*£8\.00 owed back/);
    fireEvent.click(screen.getByRole('button', { name: 'Give money back' }));
    const form = screen.getByRole('form', { name: 'Give money back' });
    expect(within(form).getByLabelText('Amount given back (GBP, optional)')).toHaveValue('8.00');
    fireEvent.change(within(form).getByLabelText('Amount given back (GBP, optional)'), { target: { value: 'lots' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Record giving it back' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the amount given back in GBP');
    fireEvent.change(within(form).getByLabelText('Amount given back (GBP, optional)'), { target: { value: '3' } });
    fireEvent.change(within(form).getByLabelText('Given back by'), { target: { value: 'cash' } });
    fireEvent.change(within(form).getByLabelText('Receipt or transaction number (optional)'), { target: { value: 'R-9' } });
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(form).getByRole('button', { name: 'Record giving it back' }));
    await waitFor(() => expect(lib.refundLibraryCharges).toHaveBeenCalledWith('org-1', {
      patron_id: 'p1', amount: '3.00', method: 'cash', reference: 'R-9', note: null,
    }));
    expect(await screen.findByText('Gave back £3.00. The library owes them £5.00 more.')).toBeInTheDocument();
  });

  it('gives money back only for those who manage circulation', async () => {
    lib.getLibraryCharges.mockResolvedValue({ ...LIST, items: [FINE, CARD, LOST], total: 3, refund_due: '8.00' });
    renderAt('/patron-desk');
    expect(await screen.findByText(/The library owes them/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Take a payment' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Give money back' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Put it towards what they owe' })).not.toBeInTheDocument();
  });

  it('puts what is owed back towards what they owe, all of it or the charges ticked', async () => {
    lib.getLibraryCharges.mockResolvedValue({ ...LIST, items: [FINE, CARD, LOST], total: 3, refund_due: '8.00' });
    lib.setOffLibraryCharges.mockResolvedValue({
      batch_id: 'b5', kind: 'set_off', amount: '3.50', currency: 'GBP', charges: [], balance: '0.00', refund_due: '4.50',
    });
    const { container } = renderAt('/patron');
    fireEvent.click(await screen.findByRole('button', { name: 'Give money back' }));
    expect(screen.getByRole('form', { name: 'Give money back' }))
      .toHaveTextContent('They owe £3.50 too: to pay that with what is owed back instead, choose “Put it towards what they owe”.');
    fireEvent.click(screen.getByRole('button', { name: 'Put it towards what they owe' }));
    const form = screen.getByRole('form', { name: 'Put it towards what they owe' });
    expect(form).toHaveTextContent('Of the £8.00 owed back to them, towards all they owe (£3.50), oldest first. No money changes hands');
    const amount = within(form).getByLabelText('Amount (GBP, optional)');
    expect(amount).toHaveValue('');
    expect(amount).toHaveAccessibleDescription('Empty: as much as can be, £3.50.');
    fireEvent.change(amount, { target: { value: 'some' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Put it towards what they owe' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the amount in GBP, or leave it empty');
    fireEvent.change(amount, { target: { value: '' } });
    fireEvent.change(within(form).getByLabelText('Note (optional)'), { target: { value: ' Agreed at the desk ' } });
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(form).getByRole('button', { name: 'Put it towards what they owe' }));
    await waitFor(() => expect(lib.setOffLibraryCharges).toHaveBeenCalledWith('org-1', {
      patron_id: 'p1', charge_ids: undefined, amount: null, note: 'Agreed at the desk',
    }));
    expect(await screen.findByText(
      'Put £3.50 owed back towards what they owe. They owe nothing now. The library owes them £4.50 more.',
    )).toBeInTheDocument();

    fireEvent.click(screen.getByRole('checkbox', { name: /Choose Charge: Replacement card/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Put it towards what they owe' }));
    const again = screen.getByRole('form', { name: 'Put it towards what they owe' });
    expect(again).toHaveTextContent('towards the 1 charge ticked (£2.25)');
    expect(within(again).getByLabelText('Amount (GBP, optional)')).toHaveAccessibleDescription('Empty: as much as can be, £2.25.');
    fireEvent.change(within(again).getByLabelText('Amount (GBP, optional)'), { target: { value: '2' } });
    fireEvent.click(within(again).getByRole('button', { name: 'Put it towards what they owe' }));
    await waitFor(() => expect(lib.setOffLibraryCharges).toHaveBeenLastCalledWith('org-1', {
      patron_id: 'p1', charge_ids: ['c2'], amount: '2.00', note: null,
    }));
  });

  it('offers a set-off only when money is owed both ways', async () => {
    lib.getLibraryCharges.mockResolvedValue({ ...LIST, items: [LOST], total: 1, balance: '0.00', refund_due: '8.00' });
    renderAt('/patron');
    expect(await screen.findByRole('button', { name: 'Give money back' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Put it towards what they owe' })).not.toBeInTheDocument();
  });

  it('shows what they owe, the limit, and each charge with what was done to it', async () => {
    const { container } = renderAt('/patron');
    expect(await screen.findByText('£3.50')).toBeInTheDocument();
    expect(screen.getByText(/At or over the library's limit of £3\.00/)).toBeInTheDocument();
    const items = screen.getAllByRole('listitem').filter((li) => li.querySelector('input[type="checkbox"]'));
    expect(items[0]).toHaveTextContent(/Overdue fine: 5 days overdue.*Field guide, copy 1.*£1\.25.*£1\.25 owed/);
    expect(items[1]).toHaveTextContent(/Charge: Replacement card.*Paid £0\.75 by cash \(R-17\)/);
    // Part paid: no cancelling; unpaid: may be cancelled.
    expect(screen.getByRole('button', { name: 'Cancel Overdue fine: 5 days overdue' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Cancel Charge: Replacement card' })).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('takes a payment towards everything, or the charges ticked', async () => {
    lib.payLibraryCharges.mockResolvedValue({ batch_id: 'b2', kind: 'payment', amount: '3.50', currency: 'GBP', charges: [], balance: '0.00' });
    renderAt('/patron');
    fireEvent.click(await screen.findByRole('button', { name: 'Take a payment' }));
    const form = screen.getByRole('form', { name: 'Take a payment' });
    expect(form).toHaveTextContent('Towards all they owe (£3.50), oldest first.');
    expect(within(form).getByLabelText('Amount paid (GBP)')).toHaveValue('3.50');
    fireEvent.change(within(form).getByLabelText('Paid by'), { target: { value: 'card' } });
    fireEvent.change(within(form).getByLabelText('Receipt or transaction number (optional)'), { target: { value: ' T-9 ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Record payment' }));
    await waitFor(() => expect(lib.payLibraryCharges).toHaveBeenCalledWith('org-1', {
      patron_id: 'p1', charge_ids: undefined, amount: '3.50', method: 'card', reference: 'T-9', note: null,
    }));
    expect(await screen.findByText('Paid £3.50. They owe nothing now.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('checkbox', { name: /Choose Charge: Replacement card/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Take a payment' }));
    const again = screen.getByRole('form', { name: 'Take a payment' });
    expect(again).toHaveTextContent('Towards the 1 charge ticked (£2.25)');
    expect(within(again).getByLabelText('Amount paid (GBP)')).toHaveValue('2.25');
    fireEvent.change(within(again).getByLabelText('Amount paid (GBP)'), { target: { value: 'two' } });
    fireEvent.click(within(again).getByRole('button', { name: 'Record payment' }));
    expect(await within(again).findByRole('alert')).toHaveTextContent('Enter the amount paid in GBP');
    lib.payLibraryCharges.mockRejectedValueOnce(new Error("That's more than is owed on that charge (£2.25)."));
    fireEvent.change(within(again).getByLabelText('Amount paid (GBP)'), { target: { value: '3' } });
    fireEvent.click(within(again).getByRole('button', { name: 'Record payment' }));
    expect(await within(again).findByRole('alert')).toHaveTextContent('more than is owed');
    expect(lib.payLibraryCharges).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ charge_ids: ['c2'], amount: '3.00', method: 'cash' }));
  });

  it('waives, saying why, and cancels a charge made in error', async () => {
    lib.waiveLibraryCharges.mockResolvedValue({ batch_id: 'b3', kind: 'waiver', amount: '1.00', currency: 'GBP', charges: [], balance: '2.50' });
    lib.cancelLibraryCharge.mockResolvedValue({ ...FINE, outstanding: '0.00', cancelled: '1.25', status: 'settled' });
    renderAt('/patron');
    fireEvent.click(await screen.findByRole('button', { name: 'Waive' }));
    const form = screen.getByRole('form', { name: 'Waive charges' });
    expect(within(form).getByLabelText('Amount (GBP, optional)')).toHaveAccessibleDescription('Empty: all of it.');
    fireEvent.change(within(form).getByLabelText('Amount (GBP, optional)'), { target: { value: '1' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Waive' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Say why it is waived.');
    fireEvent.change(within(form).getByLabelText('Why'), { target: { value: 'First time' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Waive' }));
    await waitFor(() => expect(lib.waiveLibraryCharges).toHaveBeenCalledWith('org-1', {
      patron_id: 'p1', charge_ids: undefined, amount: '1.00', reason: 'First time',
    }));
    expect(await screen.findByText('Waived £1.00. They owe £2.50.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Cancel Overdue fine: 5 days overdue' }));
    const cancel = screen.getByRole('form', { name: 'Cancel Overdue fine: 5 days overdue' });
    fireEvent.change(within(cancel).getByLabelText('Why it was made in error'), { target: { value: 'Returned on time' } });
    fireEvent.click(within(cancel).getByRole('button', { name: 'Cancel the charge' }));
    await waitFor(() => expect(lib.cancelLibraryCharge).toHaveBeenCalledWith('org-1', 'c1', 'Returned on time'));
    expect(await screen.findByText('Cancelled £1.25 of Overdue fine: 5 days overdue.')).toBeInTheDocument();
  });

  it('adds a charge, about a copy if given', async () => {
    lib.addLibraryCharge.mockResolvedValue(charge('c3', { kind: 'manual', kind_label: 'Charge', description: 'Damaged cover', amount: '4.50' }));
    renderAt('/patron-desk');
    expect(await screen.findByRole('button', { name: 'Take a payment' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Waive' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Cancel / })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Add a charge' }));
    const form = screen.getByRole('form', { name: 'Add a charge' });
    fireEvent.change(within(form).getByLabelText('Amount (GBP)'), { target: { value: '4.5' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Charge' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Say what the charge is for.');
    fireEvent.change(within(form).getByLabelText('For'), { target: { value: 'Damaged cover' } });
    fireEvent.change(within(form).getByLabelText("Copy's barcode (optional)"), { target: { value: 'A-1' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Charge' }));
    await waitFor(() => expect(lib.addLibraryCharge).toHaveBeenCalledWith('org-1', {
      patron_id: 'p1', amount: '4.50', description: 'Damaged cover', barcode: 'A-1',
    }));
    expect(await screen.findByText('Charged £4.50 for Damaged cover.')).toBeInTheDocument();
  });

  it('says when they owe nothing', async () => {
    lib.getLibraryCharges.mockResolvedValue({ ...LIST, items: [], total: 0, balance: '0.00', outstanding_total: '0.00' });
    renderAt('/patron');
    expect(await screen.findByText('Owes nothing.')).toBeInTheDocument();
    expect(await screen.findByText('Nothing owed.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Take a payment' })).not.toBeInTheDocument();
  });
});

describe('privacy settings', () => {
  it('chooses when loans stop naming the patron: within the hour, after days, or never', async () => {
    lib.updateLibrarySettings.mockImplementation(async (_org, body) => ({ ...SETTINGS, ...body }));
    const { container } = renderAt('/organizations/org-1/library/settings');
    const section = await screen.findByRole('region', { name: 'Privacy' });
    expect(await within(section).findByRole('radio', { name: 'Within the hour after it ends' })).toBeChecked();
    expect(section).toHaveTextContent('a code that tells one borrower from another without saying who');
    fireEvent.click(within(section).getByRole('radio', { name: 'A number of days after it ends' }));
    const days = within(section).getByLabelText('Days after it ends');
    fireEvent.change(days, { target: { value: 'soon' } });
    fireEvent.click(within(section).getByRole('button', { name: 'Save privacy setting' }));
    expect(await within(section).findByText('Enter a whole number of days, 1 to 3650.')).toBeInTheDocument();
    expect(days).toHaveFocus();
    expect(lib.updateLibrarySettings).not.toHaveBeenCalled();
    fireEvent.change(days, { target: { value: '30' } });
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(section).getByRole('button', { name: 'Save privacy setting' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', { anonymize_after_days: 30 }));
    expect(await within(section).findByText('Saved. Loans and holds stop naming the patron 30 days after they end.')).toBeInTheDocument();

    fireEvent.click(within(section).getByRole('radio', { name: 'Never: keep each patron’s history' }));
    fireEvent.click(within(section).getByRole('button', { name: 'Save privacy setting' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenLastCalledWith('org-1', { anonymize_after_days: null }));
    expect(await within(section).findByText('Saved. Loans and holds keep naming the patron: each patron’s history is kept.')).toBeInTheDocument();

    fireEvent.click(within(section).getByRole('radio', { name: 'Within the hour after it ends' }));
    fireEvent.click(within(section).getByRole('button', { name: 'Save privacy setting' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenLastCalledWith('org-1', { anonymize_after_days: 0 }));
    expect(await within(section).findByText('Saved. Loans and holds stop naming the patron within the hour after they end.')).toBeInTheDocument();
  });

  it('shows a saved choice, read-only without permission to manage settings', async () => {
    grant(['library.view']);
    lib.getLibrarySettings.mockResolvedValue({ ...SETTINGS, anonymize_after_days: null });
    renderAt('/organizations/org-1/library/settings');
    const section = await screen.findByRole('region', { name: 'Privacy' });
    const never = await within(section).findByRole('radio', { name: 'Never: keep each patron’s history' });
    expect(never).toBeChecked();
    expect(never).toBeDisabled();
    expect(within(section).queryByRole('button', { name: 'Save privacy setting' })).not.toBeInTheDocument();
    expect(within(section).queryByRole('button', { name: 'Save how long the log keeps' })).not.toBeInTheDocument();
    expect(within(section).getByRole('radio', { name: 'For a number of days' })).toBeDisabled();
  });

  it("chooses how long the log of who saw patrons' details keeps a day: a year unless changed", async () => {
    lib.updateLibrarySettings.mockImplementation(async (_org, body) => ({ ...SETTINGS, ...body }));
    renderAt('/organizations/org-1/library/settings');
    const section = await screen.findByRole('region', { name: 'Privacy' });
    const form = await within(section).findByRole('form', { name: "How long the log of who saw patrons' details keeps" });
    expect(within(form).getByRole('link', { name: 'log of who saw them' })).toHaveAttribute(
      'href', '/organizations/org-1/library/patron-reads');
    expect(within(form).getByRole('radio', { name: 'For a number of days' })).toBeChecked();
    const days = within(form).getByLabelText('Days');
    expect(days).toHaveValue('365');
    fireEvent.change(days, { target: { value: '0' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save how long the log keeps' }));
    expect(await within(form).findByText('Enter a whole number of days, 1 to 3650.')).toBeInTheDocument();
    expect(days).toHaveFocus();
    expect(lib.updateLibrarySettings).not.toHaveBeenCalled();
    fireEvent.change(days, { target: { value: '90' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save how long the log keeps' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', { patron_reads_kept_days: 90 }));
    expect(await within(section).findByText('Saved. The log keeps each day for 90 days.')).toBeInTheDocument();
    fireEvent.click(within(form).getByRole('radio', { name: 'For good' }));
    fireEvent.click(within(form).getByRole('button', { name: 'Save how long the log keeps' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenLastCalledWith('org-1', { patron_reads_kept_days: null }));
    expect(await within(section).findByText('Saved. The log keeps every day.')).toBeInTheDocument();
  });
});

describe('fine settings', () => {
  it('saves the currency and the limit, checking both', async () => {
    lib.updateLibrarySettings.mockResolvedValue({ ...SETTINGS, currency: 'GBP', fines_limit: '10.00' });
    renderAt('/organizations/org-1/library/settings');
    const section = await screen.findByRole('region', { name: 'Fines' });
    const currency = await within(section).findByLabelText('Currency');
    expect(currency).toHaveValue('USD');
    fireEvent.change(currency, { target: { value: 'pounds' } });
    fireEvent.click(within(section).getByRole('button', { name: 'Save fine settings' }));
    expect(await within(section).findByText(/three-letter code, such as USD/, { selector: 'p.text-semantic-error' })).toBeInTheDocument();
    expect(currency).toHaveFocus();
    fireEvent.change(currency, { target: { value: 'gbp' } });
    const limit = within(section).getByLabelText('Most a patron may owe (optional)');
    fireEvent.change(limit, { target: { value: '0' } });
    fireEvent.click(within(section).getByRole('button', { name: 'Save fine settings' }));
    expect(await within(section).findByText(/Enter an amount more than 0/)).toBeInTheDocument();
    expect(limit).toHaveFocus();
    fireEvent.change(limit, { target: { value: '10' } });
    fireEvent.click(within(section).getByRole('button', { name: 'Save fine settings' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', { currency: 'GBP', fines_limit: '10.00' }));
    expect(await within(section).findByText("Saved. Patrons who owe £10.00 or more can't borrow, renew or place holds.")).toBeInTheDocument();
  });
});
