import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryInventoriesPage from '../../pages/library/LibraryInventoriesPage';
import LibraryInventoryPage from '../../pages/library/LibraryInventoryPage';
import { rangeText, scanSentence } from '../../components/library/inventoryText';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type {
  LibraryInventory, LibraryInventoryDetail, LibraryInventoryResults, LibraryInventoryScan,
} from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryInventories: vi.fn(),
    startLibraryInventory: vi.fn(),
    getLibraryInventory: vi.fn(),
    scanLibraryInventory: vi.fn(),
    getLibraryInventoryResults: vi.fn(),
    downloadLibraryInventoryResults: vi.fn(),
    markLibraryInventoryMissing: vi.fn(),
    closeLibraryInventory: vi.fn(),
    deleteLibraryInventory: vi.fn(),
    getShelvingLocations: vi.fn(),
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

const INVENTORY: LibraryInventory = {
  inventory_id: 'inv-1', name: 'Stacks, spring', location_id: 'loc-1', location: 'Main, Stacks',
  call_number_from: 'QA76', call_number_to: 'QA80', notes: 'Before the move', status: 'open', marked_missing: 0,
  started_at: '2026-12-03T15:00:00Z', started_by: 'Rosa', closed_at: null, closed_by: null, scanned: 3,
};
const COUNTS = {
  scanned: 3, copies: 3, misplaced: 1, out_of_order: 0,
  by_outcome: { shelf: 2, on_loan: 0, status: 0, found: 1, lost: 0, withdrawn: 0, unknown: 0, again: 0 },
};
const scan = (barcode: string, extra: Partial<LibraryInventoryScan> = {}): LibraryInventoryScan => ({
  scan_id: `s-${barcode}`, barcode, outcome: 'shelf', outcome_label: 'On the shelf', item_status: 'Available',
  misplaced: false, belongs_at: null, out_of_order: false, scanned_at: '2026-12-03T15:05:00Z', item_id: `i-${barcode}`,
  title: `Title ${barcode}`, call_number: 'QA76.73 .P98', copy_label: null, location: 'Main, Stacks', ...extra,
});
const DETAIL: LibraryInventoryDetail = {
  ...INVENTORY, counts: COUNTS, not_seen: 2,
  recent: [scan('R1', { misplaced: true, belongs_at: 'Reading Room (QA80 .R1)' }), scan('A1')],
};
const row = (barcode: string, extra = {}) => ({
  item_id: `i-${barcode}`, barcode, title: `Title ${barcode}`, call_number: 'QA77', copy_label: null, location: 'Main, Stacks',
  status: 'Available', outcome_label: null, item_status: null, belongs_at: null, scanned_at: null, ...extra,
});
const RESULTS: LibraryInventoryResults = {
  shown: 500,
  lists: [
    { key: 'not_seen', label: 'Not seen', total: 2, rows: [row('A2'), row('A4')] },
    { key: 'misplaced', label: 'Shelved elsewhere', total: 1,
      rows: [row('R1', { belongs_at: 'Reading Room (QA80 .R1)', scanned_at: '2026-12-03T15:05:00Z' })] },
    { key: 'out_of_order', label: 'Out of shelf order', total: 0, rows: [] },
    { key: 'on_loan', label: 'On loan', total: 0, rows: [] },
    { key: 'status', label: 'Not expected on the shelf', total: 0, rows: [] },
    { key: 'found', label: 'Was missing, now found', total: 0, rows: [] },
    { key: 'lost', label: 'Declared lost', total: 0, rows: [] },
    { key: 'withdrawn', label: 'Withdrawn', total: 0, rows: [] },
    { key: 'unknown', label: 'Unknown barcodes', total: 0, rows: [] },
  ],
};

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/inventory" element={<LibraryInventoriesPage />} />
          <Route path="/organizations/:orgId/library/inventory/:inventoryId" element={<LibraryInventoryPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
const LIST = '/organizations/org-1/library/inventory';
const PAGE = `${LIST}/inv-1`;

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryInventories.mockResolvedValue({ items: [INVENTORY, { ...INVENTORY, inventory_id: 'inv-0', name: 'Last year',
    status: 'closed', call_number_from: null, call_number_to: null, marked_missing: 4, closed_at: '2025-12-01T10:00:00Z' }] });
  lib.getLibraryInventory.mockResolvedValue(DETAIL);
  lib.getLibraryInventoryResults.mockResolvedValue(RESULTS);
  lib.getShelvingLocations.mockResolvedValue({
    items: [
      { location_id: 'loc-1', path: 'Main, Stacks', is_active: true } as never,
      { location_id: 'loc-2', path: 'Old annex', is_active: false } as never,
    ],
    total: 2,
  });
  Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:inventory'), revokeObjectURL: vi.fn() });
});

describe('rangeText', () => {
  it('says which call numbers', () => {
    const r = (from: string | null, to: string | null) => rangeText({ call_number_from: from, call_number_to: to });
    expect([r('QA76', 'QA80'), r('QA76', 'QA76'), r('QA76', null), r(null, 'QA80'), r(null, null)]).toEqual([
      'QA76 to QA80', 'QA76 only', 'QA76 onwards', 'up to QA80', 'All call numbers']);
  });
});

describe('scanSentence', () => {
  it('says what the scan found', () => {
    expect(scanSentence(scan('A1'))).toBe('A1, Title A1: On the shelf.');
    expect(scanSentence(scan('R1', { misplaced: true, belongs_at: 'Reading Room (QA80 .R1)', out_of_order: true })))
      .toBe('R1, Title R1: On the shelf; shelved elsewhere: belongs at Reading Room (QA80 .R1); out of shelf order.');
    expect(scanSentence(scan('P1', { outcome: 'status', outcome_label: 'Not expected on the shelf', item_status: 'Paged' })))
      .toBe('P1, Title P1: Not expected on the shelf (Paged).');
    expect(scanSentence(scan('NOPE', { outcome: 'unknown', outcome_label: 'No copy has this barcode', title: null })))
      .toBe('NOPE: No copy has this barcode.');
  });
});

describe('LibraryInventoriesPage', () => {
  it('lists the inventories and starts one', async () => {
    lib.startLibraryInventory.mockResolvedValue({ ...DETAIL, inventory_id: 'inv-2' });
    const { container } = renderAt(LIST);
    const list = await screen.findByRole('region', { name: 'Inventories' });
    expect(await within(list).findByRole('link', { name: 'Stacks, spring' })).toHaveAttribute('href', `${LIST}/inv-1`);
    expect(within(list).getByText('QA76 to QA80')).toBeInTheDocument();
    expect(within(list).getByText('All call numbers')).toBeInTheDocument();
    expect(within(list).getByText('Closed')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    const form = screen.getByRole('region', { name: 'Start an inventory' });
    fireEvent.click(within(form).getByRole('button', { name: 'Start the inventory' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Give the inventory a name');
    fireEvent.change(within(form).getByRole('textbox', { name: 'Name' }), { target: { value: ' Stacks ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Start the inventory' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Choose the shelving location');
    const select = within(form).getByRole('combobox', { name: 'Shelving location' });
    // Inactive locations aren't offered.
    expect(within(select).queryByRole('option', { name: 'Old annex' })).not.toBeInTheDocument();
    fireEvent.change(select, { target: { value: 'loc-1' } });
    fireEvent.change(within(form).getByRole('textbox', { name: 'From call number' }), { target: { value: ' QA76 ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Start the inventory' }));
    await waitFor(() => expect(lib.startLibraryInventory).toHaveBeenCalledWith('org-1', {
      name: 'Stacks', location_id: 'loc-1', call_number_from: 'QA76', call_number_to: null, notes: null,
    }));
    await waitFor(() => expect(lib.getLibraryInventory).toHaveBeenCalledWith('org-1', 'inv-2'));
  });

  it('only lists, for those who may only look', async () => {
    grant(['library.view']);
    renderAt(LIST);
    expect(await screen.findByRole('link', { name: 'Stacks, spring' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Start an inventory' })).not.toBeInTheDocument();
  });

  it('says when the list could not be loaded', async () => {
    lib.getLibraryInventories.mockRejectedValue(new Error('Network down'));
    renderAt(LIST);
    expect(await screen.findByRole('alert')).toHaveTextContent('The inventories could not be loaded: Network down');
  });
});

describe('LibraryInventoryPage', () => {
  it('shows what it is, its counts, the latest scans and what it found', async () => {
    const { container } = renderAt(PAGE);
    expect(await screen.findByRole('heading', { level: 1, name: 'Stacks, spring' })).toBeInTheDocument();
    expect(screen.getByText(/Main, Stacks/)).toBeInTheDocument();
    expect(screen.getByText(/^Started/)).toHaveTextContent('by Rosa');
    expect(screen.getByText('Not seen yet').nextSibling).toHaveTextContent('2');
    const recent = screen.getByRole('region', { name: 'Latest scans' });
    expect(within(recent).getByText('Shelved elsewhere: belongs at Reading Room (QA80 .R1)')).toBeInTheDocument();
    const found = screen.getByRole('region', { name: 'What it found' });
    expect(await within(found).findByRole('heading', { name: 'Not seen (2)' })).toBeInTheDocument();
    expect(within(found).getByRole('heading', { name: 'Shelved elsewhere (1)' })).toBeInTheDocument();
    // Empty lists aren't shown.
    expect(within(found).queryByRole('heading', { name: /Declared lost/ })).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('scans one at a time, and queues what is read while one is being sent', async () => {
    let finish: (v: Awaited<ReturnType<typeof libraryApi.scanLibraryInventory>>) => void = () => {};
    lib.scanLibraryInventory
      .mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }))
      .mockResolvedValueOnce({
        scans: [scan('B2'), scan('R1', { misplaced: true, belongs_at: 'Reading Room (QA80 .R1)' })], counts: COUNTS,
      });
    renderAt(PAGE);
    const box = await screen.findByRole('textbox', { name: 'Barcode' });
    fireEvent.change(box, { target: { value: ' A1 ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Scan' }));
    expect(box).toHaveValue('');
    fireEvent.change(box, { target: { value: 'B2' } });
    fireEvent.submit(box.closest('form') as HTMLFormElement);
    fireEvent.change(box, { target: { value: 'R1' } });
    fireEvent.submit(box.closest('form') as HTMLFormElement);
    expect(lib.scanLibraryInventory).toHaveBeenCalledTimes(1);
    expect(lib.scanLibraryInventory).toHaveBeenLastCalledWith('org-1', 'inv-1', ['A1']);
    finish({ scans: [scan('A1')], counts: COUNTS });
    await waitFor(() => expect(lib.scanLibraryInventory).toHaveBeenLastCalledWith('org-1', 'inv-1', ['B2', 'R1']));
    const scanRegion = screen.getByRole('region', { name: 'Scan' });
    expect(await within(scanRegion).findByText(/Scanned 2\. 1 need seeing to; the last: R1, Title R1/))
      .toBeInTheDocument();
  });

  it('says what one scan found, and when it could not be sent', async () => {
    lib.scanLibraryInventory
      .mockResolvedValueOnce({ scans: [scan('A5', { outcome: 'on_loan', outcome_label: 'On loan: take it to the desk to check it in' })], counts: COUNTS })
      .mockRejectedValueOnce(new Error('This inventory is closed.'));
    renderAt(PAGE);
    const box = await screen.findByRole('textbox', { name: 'Barcode' });
    fireEvent.change(box, { target: { value: 'A5' } });
    fireEvent.submit(box.closest('form') as HTMLFormElement);
    const region = screen.getByRole('region', { name: 'Scan' });
    expect(await within(region).findByText('A5, Title A5: On loan: take it to the desk to check it in.'))
      .toBeInTheDocument();
    fireEvent.change(box, { target: { value: 'A6' } });
    fireEvent.submit(box.closest('form') as HTMLFormElement);
    expect(await within(region).findByRole('alert')).toHaveTextContent('A6 could not be scanned: This inventory is closed.');
  });

  it("scans a handheld scanner's file", async () => {
    lib.scanLibraryInventory.mockResolvedValue({ scans: [scan('A1'), scan('A2'), scan('A3')], counts: COUNTS });
    renderAt(PAGE);
    const file = new File(['A1\r\nA2\n\n A3 \n'], 'shelf.txt', { type: 'text/plain' });
    fireEvent.change(await screen.findByLabelText('Load a file of barcodes'), { target: { files: [file] } });
    await waitFor(() => expect(lib.scanLibraryInventory).toHaveBeenCalledWith('org-1', 'inv-1', ['A1', 'A2', 'A3']));
    expect(await screen.findByText(/Scanned 3\. All on the shelf, in place\./)).toBeInTheDocument();
  });

  it('marks what was not seen missing, after asking', async () => {
    lib.markLibraryInventoryMissing.mockResolvedValue({ marked: 1, skipped: 1, not_seen: 1 });
    renderAt(PAGE);
    const found = await screen.findByRole('region', { name: 'What it found' });
    const mark = await within(found).findByRole('button', { name: 'Mark 0 missing' });
    // Stays focusable with nothing chosen (aria-disabled), and does nothing.
    expect(mark).toHaveAttribute('aria-disabled', 'true');
    expect(mark).not.toBeDisabled();
    fireEvent.click(mark);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    fireEvent.click(within(found).getByRole('checkbox', { name: /Choose all/ }));
    const markTwo = within(found).getByRole('button', { name: 'Mark 2 missing' });
    expect(markTwo).not.toHaveAttribute('aria-disabled');
    markTwo.focus();
    fireEvent.click(markTwo);
    expect(await screen.findByText(/^They weren't scanned/)).toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: 'Mark missing' }));
    await waitFor(() => expect(lib.markLibraryInventoryMissing).toHaveBeenCalledWith('org-1', 'inv-1', ['i-A2', 'i-A4']));
    expect(await within(found).findByText('Marked 1 copy missing. 1 had been seen meanwhile, so were left as they are.'))
      .toBeInTheDocument();
    // The dialog gave focus back to the button, which still has it: nothing chosen now.
    expect(within(found).getByRole('button', { name: 'Mark 0 missing' })).toHaveFocus();
    fireEvent.click(within(found).getByRole('checkbox', { name: 'Choose A2, Title A2' }));
    fireEvent.click(within(found).getByRole('button', { name: 'Mark 1 missing' }));
    expect(await screen.findByText(/^It wasn't scanned and hasn't been handled/)).toBeInTheDocument();
  });

  it('downloads every list', async () => {
    lib.downloadLibraryInventoryResults.mockResolvedValue({ blob: new Blob(['x']), filename: 'inventory-2026-12-03.csv' });
    renderAt(PAGE);
    fireEvent.click(await screen.findByRole('button', { name: 'Download every list (CSV)' }));
    expect(await screen.findByText('Downloaded inventory-2026-12-03.csv.')).toBeInTheDocument();
    expect(lib.downloadLibraryInventoryResults).toHaveBeenCalledWith('org-1', expect.objectContaining({ inventory_id: 'inv-1' }));
  });

  it('closes, after asking', async () => {
    lib.closeLibraryInventory.mockResolvedValue({ ...DETAIL, status: 'closed', closed_at: '2026-12-03T17:00:00Z', closed_by: 'Rosa' });
    renderAt(PAGE);
    fireEvent.click(await screen.findByRole('button', { name: 'Close the inventory' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Close it' }));
    await waitFor(() => expect(lib.closeLibraryInventory).toHaveBeenCalledWith('org-1', 'inv-1'));
    expect(await screen.findByText('Closed: nothing more is scanned or marked missing.')).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'Barcode' })).not.toBeInTheDocument();
  });

  it('closed: no scanning or marking; deleted, after asking, when it marked nothing', async () => {
    lib.getLibraryInventory.mockResolvedValue({ ...DETAIL, status: 'closed', closed_at: '2026-12-03T17:00:00Z' });
    lib.deleteLibraryInventory.mockResolvedValue(undefined);
    renderAt(PAGE);
    expect(await screen.findByText('Closed: nothing more is scanned or marked missing.')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Scan' })).not.toBeInTheDocument();
    const found = screen.getByRole('region', { name: 'What it found' });
    await within(found).findByRole('heading', { name: 'Not seen (2)' });
    expect(within(found).queryByRole('checkbox')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(lib.deleteLibraryInventory).toHaveBeenCalledWith('org-1', 'inv-1'));
    expect(await screen.findByRole('region', { name: 'Inventories' })).toBeInTheDocument();
  });

  it('keeps one that marked copies missing, and only shows it to those who may only look', async () => {
    grant(['library.view', 'library.delete']);
    lib.getLibraryInventory.mockResolvedValue({ ...DETAIL, marked_missing: 3 });
    renderAt(PAGE);
    expect(await screen.findByText('Marked 3 copies missing.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Close the inventory' })).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'Barcode' })).not.toBeInTheDocument();
  });

  it('says when it could not be loaded', async () => {
    lib.getLibraryInventory.mockRejectedValue(new Error('Inventory not found'));
    renderAt(PAGE);
    expect(await screen.findByRole('alert')).toHaveTextContent('The inventory could not be loaded: Inventory not found');
    expect(screen.getByRole('link', { name: 'All inventories' })).toHaveAttribute('href', LIST);
  });
});
