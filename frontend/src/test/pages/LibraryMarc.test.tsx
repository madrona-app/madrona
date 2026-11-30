import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryImportPage from '../../pages/library/LibraryImportPage';
import LibraryRecordsPage from '../../pages/library/LibraryRecordsPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { MarcPreview } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    previewMarcImport: vi.fn(),
    runMarcImport: vi.fn(),
    exportMarc: vi.fn(),
    getBibRecords: vi.fn(),
  };
});

const lib = vi.mocked(libraryApi);
const perms = vi.mocked(usePermissionsHook.usePermissions);

const PREVIEW: MarcPreview = {
  dry_run: true, total: 3, new: 2, duplicates: 1, by_type: { book: 2, braille: 1 },
  errors: ['Record 4 could not be read: RecordLengthInvalid'],
  unknown_locations: ['ANNEX'],
  records: [
    { index: 1, title: 'The story of my life', record_type: 'book', statement_of_responsibility: 'Helen Keller',
      date_display: '1903', isbn: null, names: 1, subjects: 2, holdings: 1, items: 2, duplicate: null, warnings: [] },
    { index: 2, title: 'Braille primer', record_type: 'braille', statement_of_responsibility: null,
      date_display: null, isbn: '9780000000001', names: 0, subjects: 0, holdings: 0, items: 0,
      duplicate: 'Same ISBN as “Braille primer”, already in the library', warnings: [] },
    { index: 3, title: 'Third', record_type: 'book', statement_of_responsibility: null, date_display: null,
      isbn: null, names: 0, subjects: 0, holdings: 1, items: 1, duplicate: null,
      warnings: ['The record has several 852 holdings; its 876 items were all put on the first.'] },
  ],
};

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library" element={<LibraryRecordsPage />} />
          <Route path="/organizations/:orgId/library/import" element={<LibraryImportPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function chooseFile() {
  const file = new File([new Uint8Array([48, 48])], 'records.mrc', { type: 'application/marc' });
  fireEvent.change(screen.getByLabelText('MARC file'), { target: { files: [file] } });
  return file;
}

beforeEach(() => {
  vi.clearAllMocks();
  perms.mockReturnValue({
    hasPermission: vi.fn().mockReturnValue(true),
    hasAnyPermission: vi.fn().mockReturnValue(true),
    hasAllPermissions: vi.fn().mockReturnValue(true),
  } as never);
});

describe('LibraryImportPage', () => {
  it('asks for a file before previewing', async () => {
    renderAt('/organizations/org-1/library/import');
    fireEvent.click(await screen.findByRole('button', { name: 'Preview import' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a MARC file first.');
    expect(screen.getByLabelText('MARC file')).toHaveFocus();
    expect(lib.previewMarcImport).not.toHaveBeenCalled();
  });

  it('previews: counts, duplicates, unknown locations and unreadable records, then imports', async () => {
    lib.previewMarcImport.mockResolvedValue(PREVIEW);
    lib.runMarcImport.mockResolvedValue({
      dry_run: false, created: 2, skipped_duplicates: 1, names_added: 1, names_matched: 0,
      subjects_added: 2, subjects_matched: 0, holdings: 2, items: 3, items_skipped: 0, warnings: [], errors: [],
    });
    const { container } = renderAt('/organizations/org-1/library/import');
    const file = chooseFile();
    fireEvent.click(screen.getByRole('button', { name: 'Preview import' }));
    await waitFor(() => expect(lib.previewMarcImport).toHaveBeenCalledWith('org-1', file, 'skip'));

    const heading = await screen.findByRole('heading', { level: 2, name: 'Preview: 3 records' });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(screen.getByText(/2 book, 1 braille\. 1 looks like a record the library already has\./)).toBeInTheDocument();
    expect(screen.getByText('ANNEX')).toBeInTheDocument();
    expect(screen.getByText('Record 4 could not be read: RecordLengthInvalid')).toBeInTheDocument();
    const table = screen.getByRole('table', { name: 'Records in the file' });
    expect(within(table).getByRole('rowheader', { name: /Braille primer/ })).toBeInTheDocument();
    expect(within(table).getByText(/already in the library\. Left out\./)).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    // Importing duplicates anyway counts them in.
    fireEvent.click(screen.getByRole('radio', { name: 'Import them anyway' }));
    expect(screen.getByRole('button', { name: 'Import 3 records' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Leave them out' }));
    fireEvent.click(screen.getByRole('button', { name: 'Import 2 records' }));
    await waitFor(() => expect(lib.runMarcImport).toHaveBeenCalledWith('org-1', file, 'skip'));
    const done = await screen.findByRole('heading', { level: 2, name: 'Imported 2 records' });
    await waitFor(() => expect(done).toHaveFocus());
    expect(screen.getByText('1 possible duplicate was left out.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Go to the catalog' })).toHaveAttribute('href', '/organizations/org-1/library');
  });

  it('shows warnings about the whole file', async () => {
    const warning = "Notes about copies here name the library that holds the copy ($5: XxOther). They are "
      + "imported as this library's.";
    lib.previewMarcImport.mockResolvedValue({ ...PREVIEW, warnings: [warning] });
    renderAt('/organizations/org-1/library/import');
    chooseFile();
    fireEvent.click(screen.getByRole('button', { name: 'Preview import' }));
    expect(await screen.findByText('About the whole file')).toBeInTheDocument();
    expect(screen.getByText(warning)).toBeInTheDocument();
  });

  it('shows a file the server cannot read as an alert', async () => {
    lib.previewMarcImport.mockRejectedValue(new Error('This is not valid MARCXML: mismatched tag'));
    renderAt('/organizations/org-1/library/import');
    chooseFile();
    fireEvent.click(screen.getByRole('button', { name: 'Preview import' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('not valid MARCXML');
  });
});

describe('LibraryRecordsPage export', () => {
  it('exports the current search in the chosen format and keeps a link to the file', async () => {
    const record = { bib_record_id: 'r1', organization_id: 'org-1', title: 'Alpha', record_type: 'book', holding_count: 0, item_count: 0 };
    lib.getBibRecords.mockResolvedValue({ items: [record] as never, total: 1, limit: 25, offset: 0 });
    lib.exportMarc.mockResolvedValue({ blob: new Blob(['x']), filename: 'library-records-20261129.mrc' });
    const createObjectURL = vi.fn().mockReturnValue('blob:export-1');
    const revokeObjectURL = vi.fn();
    Object.assign(URL, { createObjectURL, revokeObjectURL });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    const { container } = renderAt('/organizations/org-1/library');
    const form = await screen.findByRole('form', { name: 'Export as MARC' });
    expect(screen.getByRole('link', { name: 'Import MARC' })).toHaveAttribute('href', '/organizations/org-1/library/import');
    expect(screen.getByRole('link', { name: 'Copy a record' })).toHaveAttribute('href', '/organizations/org-1/library/copy');
    fireEvent.change(screen.getByRole('combobox', { name: 'Record type' }), { target: { value: 'book' } });
    fireEvent.change(within(form).getByRole('combobox', { name: 'Export format' }), { target: { value: 'marc' } });
    fireEvent.click(await within(form).findByRole('button', { name: 'Export 1 matching record' }));
    await waitFor(() => expect(lib.exportMarc).toHaveBeenCalledWith('org-1', { format: 'marc', q: undefined, record_type: 'book' }));
    expect(click).toHaveBeenCalled();
    expect(await within(form).findByRole('link', { name: 'Download library-records-20261129.mrc again' })).toHaveAttribute('href', 'blob:export-1');
    expect((await checkA11y(container)).violations).toEqual([]);
    click.mockRestore();
  });
});
