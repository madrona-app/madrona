import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryLoansPage from '../../pages/library/LibraryLoansPage';
import LibraryToCatalogPage from '../../pages/library/LibraryToCatalogPage';
import BriefRecordNotice from '../../components/library/BriefRecordNotice';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import { ApiError } from '../../lib/apiClient';
import type { LibraryDeskPatron, LibraryLoan } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryLoans: vi.fn(),
    checkOutLibraryLoan: vi.fn(),
    findLibraryPatronByCard: vi.fn(),
    getLibraryDeskPatron: vi.fn(),
    fastAddLibraryCopy: vi.fn(),
    getLibraryToCatalog: vi.fn(),
    getShelvingLocations: vi.fn(),
    getLibraryTypes: vi.fn(),
    updateBibRecord: vi.fn(),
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

const LENT = {
  loan_id: 'l-new',
  patron: { patron_id: 'p1', display_name: 'Okafor, Ada', card_number: 'P-1', expires_on: null, status: 'current', blocked: false },
  item: { item_id: 'i-new', holding_id: 'h-new', bib_record_id: 'r-new', title: 'A gift', statement_of_responsibility: null,
    barcode: 'NEW-1', copy_number: null, enumeration: null, chronology: null, call_number: null, location_id: null,
    location_path: null, status: 'checked_out', restricted: false, not_for_loan: false },
  loan_policy: { id: 'pol', name: 'Standard', max_renewals: 2 }, loaned_at: '2026-12-03T10:00:00Z', loaned_by: 'Desk',
  due_at: '2026-12-24T04:59:00Z', due_on: '2026-12-23', due_time: null, overdue: false, renewals: 0, last_renewed_at: null, returned_at: null, returned_by: null,
} as unknown as LibraryLoan;

const ADA: LibraryDeskPatron = {
  patron_id: 'p1', display_name: 'Okafor, Ada', card_number: 'P-1', expires_on: null, status: 'current', blocked: false,
  category_name: 'Adult', cannot_borrow: null, on_loan: 0, overdue: 0, owed: '0.00', currency: 'USD', holds_ready: [], holds_waiting: 0,
};

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/loans" element={<LibraryLoansPage />} />
          <Route path="/organizations/:orgId/library/to-catalog" element={<LibraryToCatalogPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryLoans.mockResolvedValue({ items: [], total: 0, limit: 25, offset: 0 });
  lib.getLibraryDeskPatron.mockResolvedValue(ADA);
  // What is scanned isn't a card.
  lib.findLibraryPatronByCard.mockRejectedValue(new ApiError('No patron in this library has that card number', 404));
  lib.getShelvingLocations.mockResolvedValue({ items: [{ location_id: 'loc-1', path: 'Main, Stacks', is_active: true } as never], total: 1 });
  lib.getLibraryTypes.mockImplementation(async (_org, kind) => ({
    items: kind === 'material-types' ? [{ id: 'mt-book', name: 'Book' } as never] : [{ id: 'lt-std', name: 'Standard' } as never],
    total: 1,
  }));
});

const DESK = '/organizations/org-1/library/loans?patron=p1';
const checkOut = () => screen.findByRole('form', { name: 'Check out to Okafor, Ada' });

async function scanUnknown() {
  const form = await checkOut();
  fireEvent.change(within(form).getByLabelText('Copy’s barcode'), { target: { value: ' NEW-1 ' } });
  fireEvent.click(within(form).getByRole('button', { name: 'Check out' }));
}

/** Nothing is asked until staff say to: a misread barcode isn't a new book. */
async function addQuickly() {
  await scanUnknown();
  fireEvent.click(await screen.findByRole('button', { name: 'Add NEW-1 quickly' }));
  return screen.findByRole('region', { name: 'Add NEW-1 quickly' });
}

describe('fast add at the desk', () => {
  it('adds a copy no record has, and lends it', async () => {
    lib.checkOutLibraryLoan
      .mockRejectedValueOnce(new Error('No copy in this library has that barcode'))
      .mockResolvedValueOnce(LENT);
    lib.fastAddLibraryCopy.mockResolvedValue({
      bib_record_id: 'r-new', holding_id: 'h-new', item_id: 'i-new', barcode: 'NEW-1', title: 'A gift',
    });
    const { container } = renderAt(DESK);
    const form = await addQuickly();
    await waitFor(() => expect(within(form).getByLabelText('Title')).toHaveFocus());
    await waitFor(() => expect(within(form).getByRole('option', { name: 'Main, Stacks' })).toBeInTheDocument());
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(form).getByRole('button', { name: 'Add it and lend it' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Give the title');
    fireEvent.change(within(form).getByLabelText('Title'), { target: { value: ' A gift ' } });
    fireEvent.change(within(form).getByLabelText('Author'), { target: { value: 'Ann Writer' } });
    fireEvent.change(within(form).getByLabelText('Kind'), { target: { value: 'large_print' } });
    fireEvent.change(within(form).getByLabelText('Shelving location'), { target: { value: 'loc-1' } });
    fireEvent.change(within(form).getByLabelText('Material type'), { target: { value: 'mt-book' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add it and lend it' }));
    await waitFor(() => expect(lib.fastAddLibraryCopy).toHaveBeenCalledWith('org-1', {
      barcode: 'NEW-1', title: 'A gift', author: 'Ann Writer', record_type: 'large_print', call_number: null,
      location_id: 'loc-1', material_type_id: 'mt-book', loan_type_id: null,
    }));
    await waitFor(() => expect(lib.checkOutLibraryLoan).toHaveBeenLastCalledWith('org-1', { patron_id: 'p1', barcode: 'NEW-1' }));
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Add NEW-1 quickly' })).not.toBeInTheDocument());
    // Only what came of it is left: not the refusal before.
    const log = within(screen.getByRole('list', { name: 'Just checked out' })).getAllByRole('listitem');
    expect(log.map((e) => e.textContent)).toEqual(['A giftChecked out, due Dec 23, 2026.']);
    expect(screen.getByLabelText('Copy’s barcode', { selector: '[aria-describedby]:focus' })).toHaveValue('');
  });

  it('says when it was added but not lent', async () => {
    lib.checkOutLibraryLoan
      .mockRejectedValueOnce(new Error('No copy in this library has that barcode'))
      .mockRejectedValueOnce(new Error('Okafor, Ada is blocked'));
    lib.fastAddLibraryCopy.mockResolvedValue({
      bib_record_id: 'r-new', holding_id: 'h-new', item_id: 'i-new', barcode: 'NEW-1', title: 'A gift',
    });
    renderAt(DESK);
    const form = await addQuickly();
    fireEvent.change(within(form).getByLabelText('Title'), { target: { value: 'A gift' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add it and lend it' }));
    expect(await screen.findByText('Added, but not lent: Okafor, Ada is blocked')).toBeInTheDocument();
  });

  it('only for those who may add records, and only for a barcode no copy has', async () => {
    grant(['library.view', 'library.circulation.view', 'library.circulation.edit']);
    lib.checkOutLibraryLoan.mockRejectedValue(new Error('No copy in this library has that barcode'));
    const { unmount } = renderAt(DESK);
    await scanUnknown();
    expect(await screen.findByText('No copy in this library has that barcode')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /quickly/ })).not.toBeInTheDocument();
    unmount();
    grant('all');
    lib.checkOutLibraryLoan.mockRejectedValue(new Error('This copy is on loan already; check it in first'));
    renderAt(DESK);
    await scanUnknown();
    expect(await screen.findByText('This copy is on loan already; check it in first')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /quickly/ })).not.toBeInTheDocument();
  });

  it('cancels', async () => {
    lib.checkOutLibraryLoan.mockRejectedValue(new Error('No copy in this library has that barcode'));
    renderAt(DESK);
    const form = await addQuickly();
    fireEvent.click(within(form).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('region', { name: /quickly/ })).not.toBeInTheDocument();
    expect(lib.fastAddLibraryCopy).not.toHaveBeenCalled();
  });
});

describe('LibraryToCatalogPage', () => {
  it('lists what is waiting, oldest first', async () => {
    lib.getLibraryToCatalog.mockResolvedValue({
      total: 2,
      items: [
        { bib_record_id: 'r-1', title: 'First gift', statement_of_responsibility: 'Ann Writer', record_type: 'book',
          barcodes: ['NEW-1'], created_at: '2026-12-01T10:00:00Z', created_by: 'Rosa' },
        { bib_record_id: 'r-2', title: 'Second gift', statement_of_responsibility: null, record_type: 'large_print',
          barcodes: ['NEW-2', 'NEW-3'], created_at: '2026-12-02T10:00:00Z', created_by: null },
      ],
    });
    const { container } = renderAt('/organizations/org-1/library/to-catalog');
    expect(await screen.findByText('2 records are waiting.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'First gift' })).toHaveAttribute('href', '/organizations/org-1/library/r-1');
    expect(screen.getByText('NEW-2, NEW-3')).toBeInTheDocument();
    expect(screen.getByText('Large print')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('nothing waiting, and a failure', async () => {
    lib.getLibraryToCatalog.mockResolvedValue({ total: 0, items: [] });
    const { unmount } = renderAt('/organizations/org-1/library/to-catalog');
    expect(await screen.findByText(/Nothing is waiting/)).toBeInTheDocument();
    unmount();
    lib.getLibraryToCatalog.mockRejectedValue(new Error('Network down'));
    renderAt('/organizations/org-1/library/to-catalog');
    expect(await screen.findByRole('alert')).toHaveTextContent('The list could not be loaded: Network down');
  });
});

describe('BriefRecordNotice', () => {
  function renderNotice(canEdit = true) {
    const onShow = vi.fn();
    const onCatalogued = vi.fn();
    render(<BriefRecordNotice orgId="org-1" recordId="r-1" canEdit={canEdit} onShow={onShow} onCatalogued={onCatalogued} />);
    return { onShow, onCatalogued };
  }

  it('marks it catalogued and shows it in the catalog', async () => {
    lib.updateBibRecord.mockResolvedValue({} as never);
    const { onShow, onCatalogued } = renderNotice();
    fireEvent.click(screen.getByRole('button', { name: 'Mark catalogued' }));
    await waitFor(() => expect(onCatalogued).toHaveBeenCalled());
    expect(lib.updateBibRecord).toHaveBeenCalledWith('org-1', 'r-1', { needs_cataloging: false });
    expect(onShow).toHaveBeenCalled();
  });

  it('or keeps it hidden', async () => {
    lib.updateBibRecord.mockResolvedValue({} as never);
    const { onShow, onCatalogued } = renderNotice();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show it in the public catalog' }));
    fireEvent.click(screen.getByRole('button', { name: 'Mark catalogued' }));
    await waitFor(() => expect(onCatalogued).toHaveBeenCalled());
    expect(onShow).not.toHaveBeenCalled();
  });

  it('says when it could not, and only offers it to those who may edit', async () => {
    lib.updateBibRecord.mockRejectedValue(new Error('Server said no'));
    const { onCatalogued } = renderNotice();
    fireEvent.click(screen.getByRole('button', { name: 'Mark catalogued' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('It could not be marked catalogued: Server said no');
    expect(onCatalogued).not.toHaveBeenCalled();
  });

  it('read only', () => {
    renderNotice(false);
    expect(screen.getByText(/hidden from the public catalog until it is catalogued/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mark catalogued' })).not.toBeInTheDocument();
  });
});
