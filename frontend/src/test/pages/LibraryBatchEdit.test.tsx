import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryBatchEditPage from '../../pages/library/LibraryBatchEditPage';
import { batchRequest, emptyBatchForm, CLEAR } from '../../components/library/batchForm';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { LibraryBatchResult } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    batchEditLibraryItems: vi.fn(),
    getShelvingLocations: vi.fn(),
    getLibraryTypes: vi.fn(),
  };
});

const lib = vi.mocked(libraryApi);
const perms = vi.mocked(usePermissionsHook.usePermissions);

function grant(keys: string[]) {
  perms.mockReturnValue({
    hasPermission: vi.fn((k: string) => keys.includes(k)),
    hasAnyPermission: vi.fn().mockReturnValue(true),
    hasAllPermissions: vi.fn().mockReturnValue(true),
  } as never);
}

const PREVIEW: LibraryBatchResult = {
  copies: [
    { item_id: 'i-1', barcode: 'A1', title: 'Programming Python', call_number: 'QA76.73 .P98', note_added: false, refused: null,
      changes: [{ field: 'Location', before: 'As its holding (Stacks)', after: 'Reading Room' }] },
    { item_id: 'i-2', barcode: 'L1', title: 'On loan', call_number: 'QA77 .L1', note_added: false, changes: [],
      refused: 'This copy is on loan, so its status is checked out; check it in first' },
    { item_id: 'i-3', barcode: 'R1', title: 'Atlas', call_number: 'G1253 .C3', note_added: false, refused: null, changes: [] },
  ],
  total: 3, changed: 1, unchanged: 1, refused: 1, applied: false,
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/batch-edit']}>
        <Routes>
          <Route path="/organizations/:orgId/library/batch-edit" element={<LibraryBatchEditPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant(['library.view', 'library.edit']);
  lib.getShelvingLocations.mockResolvedValue({
    items: [{ location_id: 'loc-stacks', path: 'Main, Stacks' } as never, { location_id: 'loc-room', path: 'Main, Reading Room' } as never],
    total: 2,
  });
  lib.getLibraryTypes.mockImplementation(async (_org, kind) => ({
    items: kind === 'material-types'
      ? [{ id: 'mt-book', name: 'Book' } as never]
      : [{ id: 'lt-reserve', name: 'Reserve' } as never],
    total: 1,
  }));
});

describe('batchRequest', () => {
  it('sends only what changes; none clears', () => {
    const form = emptyBatchForm();
    form.barcodes = 'A1\n A2 \n\n';
    form.values.location_id = 'loc-room';
    form.values.temporary_location_id = CLEAR;
    form.newStatus = 'missing';
    form.flags.withdrawn = 'set';
    form.reasons.withdrawn = ' Worn out ';
    form.flags.not_for_loan = 'clear';
    expect(batchRequest(form)).toEqual({
      select: { barcodes: ['A1', 'A2'] },
      changes: {
        location_id: 'loc-room', temporary_location_id: null, status: 'missing',
        withdrawn: { set: true, reason: 'Worn out' }, not_for_loan: { set: false },
      },
    });
    const filtered = { ...emptyBatchForm(), which: 'filter' as const, location: 'loc-stacks', from: ' QA76 ', status: 'available',
      addNote: true, noteType: 'action' as const, noteText: ' Rebound ', notePrivate: true };
    expect(batchRequest(filtered)).toEqual({
      select: { location_id: 'loc-stacks', call_number_from: 'QA76', status: 'available' },
      changes: { note: { note_type: 'action', text: 'Rebound', is_private: true } },
    });
  });

  it('says what is missing', () => {
    expect(batchRequest(emptyBatchForm())).toBe('Scan or enter at least one barcode.');
    expect(batchRequest({ ...emptyBatchForm(), which: 'filter' })).toBe('Choose a location, a material type or a status.');
    expect(batchRequest({ ...emptyBatchForm(), barcodes: 'A1' })).toBe('Choose what to change.');
    expect(batchRequest({ ...emptyBatchForm(), barcodes: 'A1', addNote: true, noteText: ' ' })).toBe('Write the note to add.');
  });
});

describe('LibraryBatchEditPage', () => {
  it('previews, then applies after asking', async () => {
    lib.batchEditLibraryItems
      .mockResolvedValueOnce(PREVIEW)
      .mockResolvedValueOnce({ ...PREVIEW, applied: true });
    const { container } = renderPage();
    fireEvent.change(screen.getByRole('textbox', { name: 'Barcodes' }), { target: { value: 'A1\nL1\nR1' } });
    const location = screen.getByRole('combobox', { name: 'Location' });
    await waitFor(() => expect(within(location).getByRole('option', { name: 'Main, Reading Room' })).toBeInTheDocument());
    fireEvent.change(location, { target: { value: 'loc-room' } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    await waitFor(() => expect(lib.batchEditLibraryItems).toHaveBeenCalledWith(
      'org-1', { barcodes: ['A1', 'L1', 'R1'] }, { location_id: 'loc-room' }, false));
    const preview = await screen.findByRole('region', { name: 'Preview' });
    expect(within(preview).getByText('Would change 1 of 3 copies. 1 already as asked. 1 can\'t be changed: see why below.'))
      .toBeInTheDocument();
    expect(within(preview).getByText('Location: As its holding (Stacks) → Reading Room')).toBeInTheDocument();
    expect(within(preview).getByText(/Can't be changed: This copy is on loan/)).toBeInTheDocument();
    expect(within(preview).getByText('Already as asked')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(screen.getByRole('button', { name: 'Apply to 1 copy' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(lib.batchEditLibraryItems).toHaveBeenLastCalledWith(
      'org-1', { barcodes: ['A1', 'L1', 'R1'] }, { location_id: 'loc-room' }, true));
    const done = await screen.findByRole('region', { name: 'Done' });
    expect(within(done).getByText(/^Changed 1 of 3 copies\./)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Apply to/ })).not.toBeInTheDocument();
  });

  it('flags with reasons, a note, and changing the form clears the preview', async () => {
    lib.batchEditLibraryItems.mockResolvedValue(PREVIEW);
    renderPage();
    fireEvent.click(screen.getByRole('radio', { name: 'By location, type or status' }));
    const at = screen.getByRole('combobox', { name: 'At location' });
    await waitFor(() => expect(within(at).getByRole('option', { name: 'Main, Stacks' })).toBeInTheDocument());
    fireEvent.change(at, { target: { value: 'loc-stacks' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Withdrawn' }), { target: { value: 'set' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Why (withdrawn)' }), { target: { value: 'Worn out' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Add a note to each copy' }));
    fireEvent.change(screen.getByRole('combobox', { name: 'Kind of note' }), { target: { value: 'provenance' } });
    expect(screen.getByRole('checkbox', { name: /Staff only/ })).not.toBeChecked();
    fireEvent.change(screen.getByRole('textbox', { name: 'Note' }), { target: { value: 'Gift of the Hill family' } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    await waitFor(() => expect(lib.batchEditLibraryItems).toHaveBeenCalledWith('org-1', { location_id: 'loc-stacks' }, {
      withdrawn: { set: true, reason: 'Worn out' },
      note: { note_type: 'provenance', text: 'Gift of the Hill family', is_private: false },
    }, false));
    expect(await screen.findByRole('region', { name: 'Preview' })).toBeInTheDocument();
    const forLoan = screen.getByRole('combobox', { name: 'Not for loan' });
    expect(within(forLoan).getAllByRole('option').map((o) => o.textContent)).toEqual(
      ['Leave as it is', 'Mark not for loan', 'For loan']);
    fireEvent.change(screen.getByRole('combobox', { name: 'Damaged' }), { target: { value: 'clear' } });
    expect(screen.queryByRole('region', { name: 'Preview' })).not.toBeInTheDocument();
  });

  it('says what was refused', async () => {
    lib.batchEditLibraryItems.mockRejectedValue(new Error('No copy has this barcode: NOPE.'));
    renderPage();
    fireEvent.change(screen.getByRole('textbox', { name: 'Barcodes' }), { target: { value: 'NOPE' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Status' }), { target: { value: 'missing' } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('No copy has this barcode: NOPE.');
    fireEvent.change(screen.getByRole('textbox', { name: 'Barcodes' }), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Scan or enter at least one barcode.');
  });

  it('takes permission to edit', () => {
    grant(['library.view']);
    renderPage();
    expect(screen.getByText('Changing copies takes permission to edit the catalog.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Preview' })).not.toBeInTheDocument();
  });
});
