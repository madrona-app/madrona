import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryPatronLoadPage from '../../pages/library/LibraryPatronLoadPage';
import LibraryPatronsPage from '../../pages/library/LibraryPatronsPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { LibraryPatronLoad } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    previewPatronLoad: vi.fn(),
    runPatronLoad: vi.fn(),
    exportLibraryPatrons: vi.fn(),
    getLibraryPatrons: vi.fn(),
    getLibraryTypes: vi.fn(),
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

const PREVIEW: LibraryPatronLoad = {
  dry_run: true, rows: 4, create: 2, update: 1, unchanged: 1, skip: 0, ignored_columns: ['branchcode', 'password'],
  problems: [], problems_total: 0,
  changes: [
    { line: 2, card_number: 'P-3', action: 'create', name: 'Cruz, Cy', fields: [] },
    { line: 3, card_number: 'P-1', action: 'update', name: 'Okafor, Ada', fields: ['Email', 'Phone'] },
    { line: 4, card_number: 'P-4', action: 'create', name: 'Diallo', fields: [] },
  ],
};

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/patrons" element={<LibraryPatronsPage />} />
          <Route path="/organizations/:orgId/library/patrons/load" element={<LibraryPatronLoadPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const csv = () => new File(['Card number,Family name\nP-3,Cruz\n'], 'patrons.csv', { type: 'text/csv' });

function choose(file: File) {
  fireEvent.change(screen.getByLabelText('CSV file'), { target: { files: [file] } });
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryTypes.mockResolvedValue({ items: [], total: 0 });
  lib.getLibraryPatrons.mockResolvedValue({ items: [], total: 0, limit: 25, offset: 0 });
});

describe('LibraryPatronLoadPage', () => {
  it('previews what loading would do, then loads', async () => {
    lib.previewPatronLoad.mockResolvedValue(PREVIEW);
    lib.runPatronLoad.mockResolvedValue({ ...PREVIEW, dry_run: false });
    const { container } = renderAt('/organizations/org-1/library/patrons/load');
    expect(screen.getByRole('heading', { name: 'Load patrons from a file' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a CSV file first.');
    expect(lib.previewPatronLoad).not.toHaveBeenCalled();

    const file = csv();
    choose(file);
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    const preview = await screen.findByRole('heading', { name: 'Preview: 4 patrons in the file' });
    expect(lib.previewPatronLoad).toHaveBeenCalledWith('org-1', file, 'update');
    const section = preview.closest('section')!;
    expect(section).toHaveTextContent('2 to register, 1 to change and 1 already as the file says.');
    expect(section).toHaveTextContent('Not read: branchcode, password.');
    const rows = within(within(section).getByRole('table')).getAllByRole('row').slice(1);
    expect(rows.map((r) => r.textContent)).toEqual([
      '2Cruz, CyP-3Register', '3Okafor, AdaP-1Change: Email, Phone', '4DialloP-4Register',
    ]);
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(within(section).getByRole('button', { name: 'Load 3 patrons' }));
    await waitFor(() => expect(lib.runPatronLoad).toHaveBeenCalledWith('org-1', file, 'update'));
    const done = (await screen.findByRole('heading', { name: 'Loaded' })).closest('section')!;
    expect(done).toHaveTextContent('2 registered, 1 changed and 1 already as the file says.');
    expect(within(done).getByRole('link', { name: 'Go to the patrons' })).toHaveAttribute('href', '/organizations/org-1/library/patrons');
  });

  it('lists every problem, and offers no load until they are put right', async () => {
    lib.previewPatronLoad.mockResolvedValue({
      ...PREVIEW, create: 1, update: 0, unchanged: 0, changes: PREVIEW.changes.slice(0, 1), problems_total: 203,
      problems: [
        { line: 3, message: 'Card number P-3 is on line 2 too.' },
        { line: 5, message: 'Expires on “31/12/2026” isn’t a date written YYYY-MM-DD.' },
      ],
    });
    const { container } = renderAt('/organizations/org-1/library/patrons/load');
    choose(csv());
    fireEvent.click(screen.getByRole('radio', { name: 'Leave them as they are' }));
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    const section = (await screen.findByRole('heading', { name: /^Preview/ })).closest('section')!;
    expect(lib.previewPatronLoad).toHaveBeenCalledWith('org-1', expect.any(File), 'skip');
    expect(section).toHaveTextContent('203 problems to put right in the file before it can be loaded');
    expect(within(section).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'Line 3: Card number P-3 is on line 2 too.',
      'Line 5: Expires on “31/12/2026” isn’t a date written YYYY-MM-DD.',
      'and 201 more',
    ]);
    expect(within(section).queryByRole('button', { name: /^Load/ })).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('says why a file could not be read, and forgets a preview when the choice changes', async () => {
    lib.previewPatronLoad.mockRejectedValueOnce(new Error("The file isn't UTF-8 text."));
    renderAt('/organizations/org-1/library/patrons/load');
    choose(csv());
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByRole('alert')).toHaveTextContent("The file isn't UTF-8 text.");

    lib.previewPatronLoad.mockResolvedValue(PREVIEW);
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    await screen.findByRole('heading', { name: /^Preview/ });
    fireEvent.click(screen.getByRole('radio', { name: 'Leave them as they are' }));
    expect(screen.queryByRole('heading', { name: /^Preview/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/^Preview ready/)).not.toBeInTheDocument();
  });

  it('is for those who may change patrons', () => {
    grant(['library.patrons.view']);
    renderAt('/organizations/org-1/library/patrons/load');
    expect(screen.getByText('Loading patrons takes the permission to change them.')).toBeInTheDocument();
    expect(screen.queryByLabelText('CSV file')).not.toBeInTheDocument();
  });
});

describe('LibraryPatronsPage files', () => {
  const createObjectURL = vi.fn(() => 'blob:patrons');
  const revokeObjectURL = vi.fn();
  beforeEach(() => {
    Object.assign(URL, { createObjectURL, revokeObjectURL });
  });

  it('downloads the patrons listed, and links to loading a file', async () => {
    lib.exportLibraryPatrons.mockResolvedValue({ blob: new Blob(['x']), filename: 'patrons-2026-12-03.csv' });
    renderAt('/organizations/org-1/library/patrons');
    expect(await screen.findByRole('link', { name: 'Load from a file' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/load');
    fireEvent.click(screen.getByRole('button', { name: 'Download as CSV' }));
    await waitFor(() => expect(lib.exportLibraryPatrons).toHaveBeenCalledWith('org-1', {
      q: undefined, category_id: undefined, status: undefined,
    }));
    expect(await screen.findByText('Downloaded every patron as patrons-2026-12-03.csv.')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'expired' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Download these as CSV' }));
    await waitFor(() => expect(lib.exportLibraryPatrons).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ status: 'expired' })));
  });

  it('says why the patrons could not be downloaded', async () => {
    lib.exportLibraryPatrons.mockRejectedValue(new Error('Permission denied'));
    renderAt('/organizations/org-1/library/patrons');
    fireEvent.click(await screen.findByRole('button', { name: 'Download as CSV' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not download the patrons: Permission denied');
  });

  it('offers neither to someone who may only look', async () => {
    grant(['library.patrons.view']);
    renderAt('/organizations/org-1/library/patrons');
    await screen.findByRole('heading', { name: 'No patrons yet' });
    expect(screen.queryByRole('button', { name: 'Download as CSV' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Load from a file' })).not.toBeInTheDocument();
  });
});
