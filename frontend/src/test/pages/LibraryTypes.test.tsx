import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryTypesPage from '../../pages/library/LibraryTypesPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { LibraryType } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryTypes: vi.fn(),
    createLibraryType: vi.fn(),
    updateLibraryType: vi.fn(),
    deleteLibraryType: vi.fn(),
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

const type = (id: string, name: string, extra: Partial<LibraryType> = {}): LibraryType => ({
  id, name, code: null, description: null, is_active: true, sort_order: 0, item_count: 0,
  created_at: null, updated_at: null, ...extra,
});
const MATERIALS = [type('mt1', 'Braille volume', { code: 'BR', item_count: 12, description: 'Press braille' }), type('mt2', 'Audio CD')];
const LOANS = [type('lt1', 'Standard loan', { item_count: 1 })];

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/types']}>
        <Routes>
          <Route path="/organizations/:orgId/library/types" element={<LibraryTypesPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryTypes.mockImplementation((_org, kind) => Promise.resolve(
    kind === 'material-types' ? { items: MATERIALS, total: MATERIALS.length } : { items: LOANS, total: LOANS.length },
  ));
});

describe('LibraryTypesPage', () => {
  it('lists both kinds in named tables with the copies that have each', async () => {
    const { container } = renderPage();
    expect(await screen.findByRole('heading', { level: 1, name: 'Material and loan types' })).toBeInTheDocument();
    const materials = await screen.findByRole('table', { name: 'Material types' });
    const braille = within(materials).getByRole('rowheader', { name: /Braille volume/ });
    expect(braille).toHaveTextContent('Press braille');
    expect(within(braille.closest('tr')!).getAllByRole('cell').map((c) => c.textContent)).toEqual(['BR', '12']);
    expect(within(await screen.findByRole('table', { name: 'Loan types' })).getByRole('button', { name: 'Standard loan' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New material type' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New loan type' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(screen.getByRole('checkbox', { name: 'Show types no longer in use' }));
    await waitFor(() => expect(lib.getLibraryTypes).toHaveBeenCalledWith('org-1', 'loan-types', { include_inactive: true }));
  });

  it('adds a loan type with trimmed values', async () => {
    lib.createLibraryType.mockResolvedValue(type('lt2', 'Short loan'));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'New loan type' }));
    const form = await screen.findByRole('form', { name: 'New loan type' });
    fireEvent.click(within(form).getByRole('button', { name: 'Add loan type' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter a name.');
    expect(within(form).getByLabelText('Name')).toHaveFocus();
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: ' Short loan ' } });
    fireEvent.change(within(form).getByLabelText('Code'), { target: { value: ' SL ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add loan type' }));
    await waitFor(() => expect(lib.createLibraryType).toHaveBeenCalledWith('org-1', 'loan-types', {
      name: 'Short loan', code: 'SL', description: null, sort_order: 0, is_active: true,
    }));
    expect(screen.getAllByRole('status').some((s) => s.textContent === 'Added Short loan.')).toBe(true);
  });

  it('marks a type not in use, and says why one copies have cannot be deleted', async () => {
    lib.updateLibraryType.mockResolvedValue({ ...MATERIALS[0], is_active: false });
    lib.deleteLibraryType.mockRejectedValue(new Error('Braille volume cannot be deleted: 12 copies have it.'));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Braille volume' }));
    const form = await screen.findByRole('form', { name: 'Edit Braille volume' });
    fireEvent.click(within(form).getByRole('checkbox', { name: 'In use (offered when describing a copy)' }));
    fireEvent.click(within(form).getByRole('button', { name: 'Save material type' }));
    await waitFor(() => expect(lib.updateLibraryType).toHaveBeenCalledWith('org-1', 'material-types', 'mt1', expect.objectContaining({
      is_active: false, name: 'Braille volume', code: 'BR',
    })));

    fireEvent.click(await screen.findByRole('button', { name: 'Braille volume' }));
    const again = await screen.findByRole('form', { name: 'Edit Braille volume' });
    fireEvent.click(within(again).getByRole('button', { name: 'Delete material type' }));
    const confirm = await screen.findByRole('dialog', { name: 'Delete Braille volume?' });
    expect(confirm).toHaveTextContent('12 copies have it, so it cannot be deleted. Give them another material type first, or mark it not in use.');
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete material type' }));
    expect(await within(again).findByRole('alert')).toHaveTextContent('12 copies have it');
  });

  it('shows someone who may only view the details, without a form', async () => {
    grant(['library.view']);
    renderPage();
    expect(await screen.findByRole('table', { name: 'Material types' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New material type' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Standard loan' }));
    const panel = await screen.findByRole('dialog', { name: 'Standard loan' });
    const copies = within(panel).getByText('Copies');
    expect(copies.nextElementSibling).toHaveTextContent('1');
    expect(screen.queryByRole('form')).not.toBeInTheDocument();
  });

  it('says what to add when a list is empty', async () => {
    lib.getLibraryTypes.mockResolvedValue({ items: [], total: 0 });
    renderPage();
    expect(await screen.findByText(/No material types yet\. For example: book, braille volume/)).toBeInTheDocument();
    expect(await screen.findByText(/No loan types yet\. For example: standard loan/)).toBeInTheDocument();
  });
});
