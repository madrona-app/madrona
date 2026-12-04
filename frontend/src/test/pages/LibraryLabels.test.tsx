import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryLabelsPage from '../../pages/library/LibraryLabelsPage';
import { labelsRequest, type LabelForm } from '../../components/library/labelForm';
import * as libraryApi from '../../lib/api/library';
import { checkA11y } from '../a11y';
import type { LibraryLabelLayout, LibraryLabelsPreview } from '../../lib/api/library';

vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryLabelLayouts: vi.fn(),
    previewLibraryLabels: vi.fn(),
    downloadLibraryLabels: vi.fn(),
    getShelvingLocations: vi.fn(),
  };
});

const lib = vi.mocked(libraryApi);

const LAYOUT: LibraryLabelLayout = {
  key: 'avery-5160', name: 'Avery 5160 and alike: 30 a sheet, 1 by 2⅝ in (Letter)', page: 'letter', columns: 3, rows: 10,
  width: 66.675, height: 25.4, top: 12.7, left: 4.7625, pitch_x: 69.85, pitch_y: 25.4, per_sheet: 30,
};
const A4: LibraryLabelLayout = { ...LAYOUT, key: 'avery-l7651', name: 'Avery L7651 and alike: 65 a sheet', page: 'a4', per_sheet: 65 };
const PREVIEW: LibraryLabelsPreview = {
  labels: [
    { item_id: 'i-1', barcode: '31010', title: 'The River at Night', call_number: 'PS3611 .A54', spine: ['PS', '3611', '.A54', 'c.1'] },
    { item_id: 'i-2', barcode: '31002', title: 'Birds', call_number: 'QL683 .N7 O78', spine: ['QL', '683', '.N7', 'O78'] },
  ],
  count: 4, sheets: 2, layout: LAYOUT,
};

const form = (extra: Partial<LabelForm> = {}): LabelForm => ({
  kind: 'spine', which: 'barcodes', barcodes: '31010\n 31002 \n\n', start: '2026-11-26', end: '2026-12-03', location: '',
  layout: 'avery-5160', custom: { page: 'letter' }, startAt: '1', perCopy: '1', symbology: 'code128',
  includeCopy: true, includeCode: false, outline: false, ...extra,
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/labels']}>
        <Routes>
          <Route path="/organizations/:orgId/library/labels" element={<LibraryLabelsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  lib.getLibraryLabelLayouts.mockResolvedValue({ items: [LAYOUT, A4] });
  lib.getShelvingLocations.mockResolvedValue({ items: [{ location_id: 'loc-1', path: 'Main Library, Stacks' } as never], total: 1 });
  Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:labels'), revokeObjectURL: vi.fn() });
});

describe('labelsRequest', () => {
  it('makes the request', () => {
    expect(labelsRequest(form(), 30)).toEqual({
      kind: 'spine', layout: 'avery-5160', start_at: 1, per_copy: 1, symbology: 'code128', include_copy: true,
      include_location_code: false, outline: false, barcodes: ['31010', '31002'],
    });
    expect(labelsRequest(form({ which: 'added', location: 'loc-1' }), 30)).toMatchObject({
      added: { start: '2026-11-26', end: '2026-12-03', location_id: 'loc-1' },
    });
    expect(labelsRequest(form({ which: 'added' }), 30)).toMatchObject({ added: { location_id: null } });
    const custom = { page: 'a4', columns: '2', rows: '5', width: '90', height: '40', top: '20', left: '15', pitch_x: '95', pitch_y: '45' };
    expect(labelsRequest(form({ layout: 'custom', custom }), 10)).toMatchObject({
      layout: 'custom', custom: { page: 'a4', columns: 2, rows: 5, width: 90, height: 40, top: 20, left: 15, pitch_x: 95, pitch_y: 45 },
    });
  });

  it('says what is wrong', () => {
    expect(labelsRequest(form({ startAt: '31' }), 30)).toBe('Start at a label from 1 to 30.');
    expect(labelsRequest(form({ startAt: '0' }), 30)).toBe('Start at a label from 1 to 30.');
    expect(labelsRequest(form({ perCopy: '11' }), 30)).toBe('Print 1 to 10 labels a copy.');
    expect(labelsRequest(form({ barcodes: ' \n ' }), 30)).toBe('Scan or enter at least one barcode.');
    expect(labelsRequest(form({ which: 'added', start: '2026-12-04' }), 30)).toBe('Choose a first day on or before the last day.');
    expect(labelsRequest(form({ layout: 'custom', custom: { page: 'letter', columns: '2' } }), undefined))
      .toBe("Enter the sheet's rows.");
  });
});

describe('LibraryLabelsPage', () => {
  it('previews spine labels for barcodes', async () => {
    lib.previewLibraryLabels.mockResolvedValue(PREVIEW);
    const { container } = renderPage();
    expect(await screen.findByRole('option', { name: /Avery 5160/ })).toBeInTheDocument();
    fireEvent.change(screen.getByRole('textbox', { name: 'Barcodes' }), { target: { value: '31010\n31002' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Labels a copy' }), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    await waitFor(() => expect(lib.previewLibraryLabels).toHaveBeenCalledWith('org-1', expect.objectContaining({
      kind: 'spine', layout: 'avery-5160', per_copy: 2, barcodes: ['31010', '31002'], include_copy: true,
    })));
    const preview = await screen.findByRole('region', { name: 'Preview' });
    expect(within(preview).getByText('4 labels for 2 copies, on 2 sheets of 30.')).toBeInTheDocument();
    expect(within(preview).getByText('.A54')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    // Changing anything clears the preview.
    fireEvent.click(screen.getByRole('checkbox', { name: /location.s code/ }));
    expect(screen.queryByRole('region', { name: 'Preview' })).not.toBeInTheDocument();
  });

  it('barcode labels, copies added, and the PDF', async () => {
    lib.downloadLibraryLabels.mockResolvedValue({ blob: new Blob(['%PDF']), filename: 'barcode-labels.pdf' });
    renderPage();
    await screen.findByRole('option', { name: /Avery 5160/ });
    fireEvent.click(screen.getByRole('radio', { name: 'Barcode labels' }));
    expect(screen.queryByRole('checkbox', { name: /Volume, year and copy/ })).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole('combobox', { name: 'Barcode' }), { target: { value: 'codabar' } });
    fireEvent.click(screen.getByRole('radio', { name: 'Copies added' }));
    fireEvent.change(screen.getByLabelText('Added from'), { target: { value: '2026-11-01' } });
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-11-30' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Shelving location' }), { target: { value: 'loc-1' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Label sheet' }), { target: { value: 'avery-l7651' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Start at label' }), { target: { value: '65' } });
    fireEvent.click(screen.getByRole('button', { name: 'Download the labels (PDF)' }));
    await waitFor(() => expect(lib.downloadLibraryLabels).toHaveBeenCalledWith('org-1', expect.objectContaining({
      kind: 'barcode', symbology: 'codabar', layout: 'avery-l7651', start_at: 65,
      added: { start: '2026-11-01', end: '2026-11-30', location_id: 'loc-1' },
    })));
    expect(await screen.findByText('Downloaded barcode-labels.pdf.')).toBeInTheDocument();
    expect(screen.getByText(/1 to 65, across then down/)).toBeInTheDocument();
  });

  it('a sheet measured by hand', async () => {
    lib.previewLibraryLabels.mockResolvedValue(PREVIEW);
    renderPage();
    await screen.findByRole('option', { name: /Avery 5160/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Label sheet' }), { target: { value: 'custom' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Barcodes' }), { target: { value: '31010' } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByRole('alert')).toHaveTextContent("Enter the sheet's columns.");
    const values: Record<string, string> = {
      Columns: '2', Rows: '5', 'Label width (mm)': '90', 'Label height (mm)': '40', 'Top margin (mm)': '20',
      'Left margin (mm)': '15', 'Label to label across (mm)': '95', 'Label to label down (mm)': '45',
    };
    for (const [name, value] of Object.entries(values)) {
      fireEvent.change(screen.getByRole('textbox', { name }), { target: { value } });
    }
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    await waitFor(() => expect(lib.previewLibraryLabels).toHaveBeenCalledWith('org-1', expect.objectContaining({
      layout: 'custom', custom: expect.objectContaining({ columns: 2, rows: 5, pitch_y: 45, page: 'letter' }),
    })));
    expect(screen.getByText(/1 to 10, across then down/)).toBeInTheDocument();
  });

  it('says what the server refused', async () => {
    lib.previewLibraryLabels.mockRejectedValue(new Error('No copy has this barcode: NOPE.'));
    renderPage();
    await screen.findByRole('option', { name: /Avery 5160/ });
    fireEvent.change(screen.getByRole('textbox', { name: 'Barcodes' }), { target: { value: 'NOPE' } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('No copy has this barcode: NOPE.');
  });
});
