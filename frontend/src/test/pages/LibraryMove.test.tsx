import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryMovePage from '../../pages/library/LibraryMovePage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { LibraryCopyLoad, LibraryHistoryLoad, LibraryLoanLoad } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    previewCopyLoad: vi.fn(),
    runCopyLoad: vi.fn(),
    previewLoanLoad: vi.fn(),
    runLoanLoad: vi.fn(),
    previewHistoryLoad: vi.fn(),
    runHistoryLoad: vi.fn(),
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

const COPIES: LibraryCopyLoad = {
  dry_run: true, rows: 4, create: 3, skip: 1, new_holdings: 2, ignored_columns: ['itemnotes'],
  problems: [], problems_total: 0,
  matched_by: [{ key: 'record_number', label: 'Record number', copies: 2 }, { key: 'isbn', label: 'ISBN', copies: 1 }],
  by_location: [{ location: 'Main Library, Stacks', copies: 2 }, { location: null, copies: 1 }],
  by_status: [{ status: 'available', label: 'Available', copies: 2 }, { status: 'lost', label: 'Lost', copies: 1 }],
  withdrawn: 1,
  copies: [
    { line: 2, barcode: 'R-0002', title: 'The River at Night', location: 'Main Library, Stacks', matched_by: 'Record number' },
    { line: 3, barcode: 'B-0001', title: 'Birds of Vermont', location: null, matched_by: 'ISBN' },
  ],
};

const LOANS: LibraryLoanLoad = {
  dry_run: true, rows: 3, create: 2, skip: 1, overdue: 1, without_policy: 1, ignored_columns: [],
  problems: [], problems_total: 0,
  warnings: [{ line: 3, message: 'This copy has been withdrawn. The loan loads without a policy…' }], warnings_total: 1,
  by_policy: [{ policy: 'Three weeks', loans: 1 }, { policy: null, loans: 1 }],
  loans: [
    { line: 2, card_number: 'P-1', patron: 'Okafor, Ada', barcode: 'R-1', title: 'The River at Night',
      loaned_at: '2026-11-10T19:05:00Z', due_at: '2026-12-01T04:59:00Z', policy: 'Three weeks' },
  ],
};

const HISTORY: LibraryHistoryLoad = {
  dry_run: true, rows: 5, create: 3, skip: 1, unknown: 1, with_borrower: 2, ignored_columns: ['branchcode'],
  problems: [], problems_total: 0,
  warnings: [{ line: 6, message: 'No copy here has barcode GONE-7, so this loan is skipped.' }], warnings_total: 1,
  by_year: [{ year: 2024, loans: 1 }, { year: 2025, loans: 2 }],
  by_category: [{ category: 'Adult', loans: 2 }, { category: null, loans: 1 }],
  loans: [
    { line: 2, barcode: 'R-1', title: 'The River at Night', loaned_at: '2025-03-01T15:00:00Z',
      returned_at: '2025-03-20T19:30:00Z', category: 'Adult' },
  ],
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/move']}>
        <Routes>
          <Route path="/organizations/:orgId/library/move" element={<LibraryMovePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function readText(file: File): Promise<string> {
  return new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.readAsText(file);
  });
}

const step = (name: RegExp) => screen.getByRole('heading', { name }).closest('li') as HTMLElement;

function choose(where: HTMLElement, text: string, name = 'items.csv') {
  const input = within(where).getByLabelText(/CSV file of/);
  fireEvent.change(input, { target: { files: [new File([text], name, { type: 'text/csv' })] } });
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
});

describe('LibraryMovePage', () => {
  it('lays out the steps in order, with where records and patrons load', () => {
    renderPage();
    expect(screen.getByRole('heading', { level: 1, name: 'Move from another system' })).toBeInTheDocument();
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual(
      ['1. Records', '2. Patrons', '3. Copies', '4. Open loans', '5. Past loans (if you want them)'],
    );
    expect(screen.getByRole('link', { name: 'import the records' })).toHaveAttribute('href', '/organizations/org-1/library/import');
    expect(screen.getByRole('link', { name: 'Load the patrons' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/load');
  });

  it('previews copies, with counts to compare, then loads them', async () => {
    lib.previewCopyLoad.mockResolvedValue(COPIES);
    lib.runCopyLoad.mockResolvedValue({ ...COPIES, dry_run: false });
    const { container } = renderPage();
    const copies = step(/3\. Copies/);
    choose(copies, 'biblionumber,barcode\nvt-1001,R-0002\n');
    fireEvent.click(within(copies).getByRole('button', { name: 'Preview' }));
    expect(await within(copies).findByRole('heading', { name: 'Preview: 4 copies in the file' })).toBeInTheDocument();
    expect(within(copies).getByText(
      '3 copies to add (with 2 new holdings) and 1 with a barcode a copy here has already, left as they are.',
    )).toBeInTheDocument();
    expect(within(copies).getByText('Not read: itemnotes.')).toBeInTheDocument();
    const byLocation = within(copies).getByRole('table', { name: 'By location' });
    expect(within(byLocation).getByRole('rowheader', { name: 'No location' })).toBeInTheDocument();
    const byStatus = within(copies).getByRole('table', { name: 'By status' });
    expect(within(byStatus).getByRole('rowheader', { name: 'Withdrawn' })).toBeInTheDocument();
    expect(within(copies).getByRole('table', { name: 'Record found by' })).toBeInTheDocument();
    expect(within(copies).getByRole('table', { name: 'Copies to add (first 2)' })).toHaveTextContent('Birds of Vermont');
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(within(copies).getByRole('button', { name: 'Load 3 copies' }));
    expect(await within(copies).findByRole('heading', { name: 'Loaded' })).toBeInTheDocument();
    expect(lib.runCopyLoad).toHaveBeenCalledTimes(1);
    const [orgId, part] = lib.runCopyLoad.mock.calls[0];
    expect(orgId).toBe('org-1');
    expect(await readText(part)).toBe('biblionumber,barcode\nvt-1001,R-0002\n');
    expect(within(copies).getByText(/^3 copies added \(with 2 new holdings\)/)).toBeInTheDocument();
  });

  it('loads a large file in parts, and says how far it got when a part fails', async () => {
    const rows = Array.from({ length: 12001 }, (_, i) => `b${i},C${i}`);
    const text = `Record number,Barcode\n${rows.join('\n')}\n`;
    lib.previewCopyLoad.mockResolvedValue({ ...COPIES, rows: 12001, create: 12001, skip: 0, new_holdings: 0 });
    lib.runCopyLoad.mockImplementation(async (_org, file) => {
      const n = (await readText(file)).trim().split('\n').length - 1;
      return { ...COPIES, dry_run: false, rows: n, create: n, skip: 0, new_holdings: 0 };
    });
    renderPage();
    const copies = step(/3\. Copies/);
    choose(copies, text);
    fireEvent.click(within(copies).getByRole('button', { name: 'Preview' }));
    expect(await within(copies).findByText(/In 3 parts, one after another/)).toBeInTheDocument();
    fireEvent.click(within(copies).getByRole('button', { name: 'Load 12,001 copies' }));
    expect(await within(copies).findByText(/^12,001 copies added/)).toBeInTheDocument();
    expect(lib.runCopyLoad).toHaveBeenCalledTimes(3);
    const sizes = await Promise.all(lib.runCopyLoad.mock.calls.map(async ([, f]) => {
      const lines = (await readText(f)).trim().split('\n');
      expect(lines[0]).toBe('Record number,Barcode');
      return lines.length - 1;
    }));
    expect(sizes).toEqual([5000, 5000, 2001]);

    // Again, the second part refused.
    lib.runCopyLoad.mockReset();
    lib.runCopyLoad
      .mockResolvedValueOnce({ ...COPIES, dry_run: false, rows: 5000, create: 5000, skip: 0, new_holdings: 0 })
      .mockRejectedValueOnce(new Error('Some of these copies were added here meanwhile: preview the file again.'));
    fireEvent.click(within(copies).getByRole('button', { name: 'Preview' }));
    fireEvent.click(await within(copies).findByRole('button', { name: 'Load 12,001 copies' }));
    expect(await within(copies).findByRole('alert')).toHaveTextContent(
      'Part 2 of 3, from line 5,002, could not be loaded: Some of these copies were added here meanwhile: preview '
      + 'the file again. The first part is loaded: 5,000 copies added. Load the file again to finish: what is here '
      + 'already is left as it is.',
    );
    expect(lib.runCopyLoad).toHaveBeenCalledTimes(2);
  });

  it('lists the problems and offers no load', async () => {
    lib.previewCopyLoad.mockResolvedValue({
      ...COPIES, create: 1, problems_total: 201,
      problems: [{ line: 5, message: 'No record in the library has Record number 9999.' }],
    });
    renderPage();
    const copies = step(/3\. Copies/);
    choose(copies, 'Barcode\nX\n');
    fireEvent.click(within(copies).getByRole('button', { name: 'Preview' }));
    expect(await within(copies).findByText('201 problems to put right in the file before it can be loaded')).toBeInTheDocument();
    expect(within(copies).getByText('Line 5: No record in the library has Record number 9999.')).toBeInTheDocument();
    expect(within(copies).getByText('and 200 more')).toBeInTheDocument();
    expect(within(copies).queryByRole('button', { name: /^Load/ })).not.toBeInTheDocument();
  });

  it('says when a file is refused, or none is chosen', async () => {
    lib.previewCopyLoad.mockRejectedValue(new Error('No column is the barcode.'));
    renderPage();
    const copies = step(/3\. Copies/);
    fireEvent.click(within(copies).getByRole('button', { name: 'Preview' }));
    expect(within(copies).getByRole('alert')).toHaveTextContent('Choose a CSV file first.');
    choose(copies, 'ISBN\n1\n');
    fireEvent.click(within(copies).getByRole('button', { name: 'Preview' }));
    expect(await within(copies).findByRole('alert')).toHaveTextContent('No column is the barcode.');
  });

  it('previews open loans, warning of those with no policy, then loads them', async () => {
    lib.previewLoanLoad.mockResolvedValue(LOANS);
    lib.runLoanLoad.mockResolvedValue({ ...LOANS, dry_run: false });
    const { container } = renderPage();
    const loans = step(/4\. Open loans/);
    choose(loans, 'cardnumber,barcode,issuedate,date_due\nP-1,R-1,2026-11-10,2026-12-01\n', 'loans.csv');
    fireEvent.click(within(loans).getByRole('button', { name: 'Preview' }));
    expect(await within(loans).findByRole('heading', { name: 'Preview: 3 loans in the file' })).toBeInTheDocument();
    expect(within(loans).getByText('2 loans to make and 1 on loan here to the same patron already, left as they are.')).toBeInTheDocument();
    expect(within(loans).getByText(/^1 loan is overdue already/)).toBeInTheDocument();
    expect(within(loans).getByText(/^1 loan loads without a policy, as the circulation rules/)).toBeInTheDocument();
    expect(within(loans).getByText('Line 3: This copy has been withdrawn. The loan loads without a policy…')).toBeInTheDocument();
    const byPolicy = within(loans).getByRole('table', { name: 'By loan policy' });
    expect(within(byPolicy).getByRole('rowheader', { name: 'No policy' })).toBeInTheDocument();
    expect(within(loans).getByRole('table', { name: 'Loans to make (first 1)' })).toHaveTextContent('Okafor, Ada (P-1)');
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(loans).getByRole('button', { name: 'Load 2 loans' }));
    expect(await within(loans).findByText(/^2 loans made/)).toBeInTheDocument();
    await waitFor(() => expect(lib.runLoanLoad).toHaveBeenCalledTimes(1));
  });

  it('previews past loans, with counts by year and category, then loads them', async () => {
    lib.previewHistoryLoad.mockResolvedValue(HISTORY);
    lib.runHistoryLoad.mockResolvedValue({ ...HISTORY, dry_run: false });
    const { container } = renderPage();
    const past = step(/5\. Past loans/);
    expect(past).toHaveTextContent('a card number is used only to count that patron once with their later loans');
    choose(past, 'barcode,issuedate,returndate\nR-1,2025-03-01,2025-03-20\n', 'history.csv');
    expect(within(past).getByText(/Up to 200,000 past loans and 20 MB/)).toBeInTheDocument();
    fireEvent.click(within(past).getByRole('button', { name: 'Preview' }));
    expect(await within(past).findByRole('heading', { name: 'Preview: 5 past loans in the file' })).toBeInTheDocument();
    expect(within(past).getByText(
      '3 past loans to add, 1 here already, left as they are and 1 of copies not here, skipped.',
    )).toBeInTheDocument();
    expect(within(past).getByText('Line 6: No copy here has barcode GONE-7, so this loan is skipped.')).toBeInTheDocument();
    expect(within(past).getByText(/2 loans have a card number of a patron here/)).toBeInTheDocument();
    const byYear = within(past).getByRole('table', { name: 'By year lent' });
    expect(within(byYear).getByRole('rowheader', { name: '2025' })).toBeInTheDocument();
    expect(within(past).getByRole('table', { name: 'By category' })).toHaveTextContent('No category');
    expect(within(past).getByRole('table', { name: 'Past loans to add (first 1)' })).toHaveTextContent('The River at Night (R-1)');
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(past).getByRole('button', { name: 'Load 3 past loans' }));
    expect(await within(past).findByText(/^3 past loans added/)).toBeInTheDocument();
    await waitFor(() => expect(lib.runHistoryLoad).toHaveBeenCalledTimes(1));
  });

  it('says which permission each load takes', () => {
    grant(['library.view']);
    renderPage();
    expect(screen.getByText('Loading copies takes the permission to add records.')).toBeInTheDocument();
    expect(screen.getAllByText('Loading loans takes the permission to set circulation policies.')).toHaveLength(2);
    expect(screen.queryByLabelText(/CSV file of/)).not.toBeInTheDocument();
  });
});
