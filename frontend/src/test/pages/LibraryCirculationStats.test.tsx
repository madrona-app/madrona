import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryCirculationStatsPage from '../../pages/library/LibraryCirculationStatsPage';
import * as libraryApi from '../../lib/api/library';
import { checkA11y } from '../a11y';
import { monthOf, today } from '../../lib/libraryDates';
import type { CirculationGroup, CirculationStatistics } from '../../lib/api/library';

vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return { ...actual, getCirculationStatistics: vi.fn(), downloadCirculationStatistics: vi.fn() };
});

const lib = vi.mocked(libraryApi);

const group = (label: string, loans: number, renewals: number, borrowers: number, extra: Partial<CirculationGroup> = {}) => ({
  label, loans, renewals, circulation: loans + renewals, active_borrowers: borrowers, ...extra,
});

const STATS: CirculationStatistics = {
  start: '2026-03-01', end: '2026-03-31', timezone: 'America/New_York',
  totals: {
    loans: 7, renewals: 3, circulation: 10, active_borrowers: 4, returns: 5, returned_late: 2, declared_lost: 1,
    declared_lost_automatically: 1, found: 1, holds_placed: 3, holds_filled: 1, holds_cancelled: 1, holds_expired: 0,
    new_registrations: 1,
  },
  by_month: [group('2026-03', 7, 3, 4, { month: '2026-03' })],
  by_record_type: [group('Book', 3, 1, 4, { record_type: 'book' }), group('A deleted copy', 1, 0, 1, { copy_deleted: true })],
  by_material_type: [group('Book', 3, 3, 3, { id: 'm1' })],
  by_loan_type: [group('No loan type', 2, 2, 2)],
  by_location: [group('Main stacks', 4, 1, 4, { id: 'l1' })],
  by_category: [
    group('Adult', 2, 3, 1, { id: 'c1', associated: false }),
    group('Staff', 2, 0, 1, { id: 'c2', associated: true }),
    group('A deleted patron', 1, 0, 1, { patron_deleted: true }),
  ],
  by_channel: [
    { via: 'desk', machine_id: null, label: 'Desk', loans: 5, renewals: 1, circulation: 6, active_borrowers: 3, returns: 4 },
    { via: 'self_check', machine_id: 's1', label: 'Self-check: Front door', loans: 1, renewals: 1, circulation: 2, active_borrowers: 1, returns: 1 },
    { via: 'catalog', machine_id: null, label: 'Catalog', loans: 0, renewals: 1, circulation: 1, active_borrowers: 1, returns: 0 },
  ],
  most_borrowed: [{ bib_record_id: 'r1', title: 'Field guide', label: 'Field guide', loans: 3, renewals: 1, active_borrowers: 4 }],
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/loans/statistics']}>
        <Routes>
          <Route path="/organizations/:orgId/library/loans/statistics" element={<LibraryCirculationStatsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const rowsOf = (title: string) => {
  const section = screen.getByRole('region', { name: title });
  return within(section).getAllByRole('row').slice(1).map((r) => [...r.children].map((c) => c.textContent));
};

beforeEach(() => {
  vi.clearAllMocks();
  lib.getCirculationStatistics.mockResolvedValue(STATS);
  Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:stats'), revokeObjectURL: vi.fn() });
});

describe('LibraryCirculationStatsPage', () => {
  it('shows the period’s figures, by month, where, copy and patron', async () => {
    const { container } = renderPage();
    const month = monthOf(today());
    await waitFor(() => expect(lib.getCirculationStatistics).toHaveBeenCalledWith('org-1', month.start, month.end));
    await screen.findByText('Circulation', { selector: 'dt' });
    const measure = (label: string) => screen.getByText(label, { selector: 'dt' }).parentElement!;
    expect(measure('Circulation')).toHaveTextContent('10Loans and renewals');
    expect(measure('Loans')).toHaveTextContent('7Renewals left out');
    expect(measure('Returns')).toHaveTextContent('52 after their due date');
    expect(measure('Declared lost')).toHaveTextContent('11 automatically; 1 lost copy found');
    expect(measure('Holds placed')).toHaveTextContent('31 filled, 1 cancelled, 0 expired');
    expect(screen.getByText(/Days run midnight to midnight, America\/New_York time/)).toBeInTheDocument();
    expect(screen.getByText(/: 7 loans, 3 renewals\.$/)).toBeInTheDocument();

    expect(rowsOf('By month')).toEqual([['March 2026', '7', '3', '10', '4']]);
    expect(rowsOf('By where')).toEqual([
      ['Desk', '5', '1', '4'], ['Self-check: Front door', '1', '1', '1'], ['Catalog', '0', '1', '0'],
    ]);
    expect(rowsOf('By record type')).toEqual([['Book', '3', '1', '4', '4'], ['A deleted copy', '1', '0', '1', '1']]);
    expect(rowsOf('By patron category')).toEqual([
      ['Adult', 'External', '2', '3', '5', '1'], ['Staff', 'Internal', '2', '0', '2', '1'],
      ['A deleted patron', '—', '1', '0', '1', '1'],
    ]);
    expect(within(screen.getByRole('region', { name: 'Most borrowed' })).getByRole('link', { name: 'Field guide' }))
      .toHaveAttribute('href', '/organizations/org-1/library/r1');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('counts a period chosen, and refuses one that ends before it starts', async () => {
    renderPage();
    await screen.findByText('Circulation', { selector: 'dt' });
    fireEvent.change(screen.getByLabelText('Period'), { target: { value: 'custom' } });
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-03-01' } });
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-03-31' } });
    await waitFor(() => expect(lib.getCirculationStatistics).toHaveBeenLastCalledWith('org-1', '2026-03-01', '2026-03-31'));
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-04-01' } });
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a first day on or before the last day.');
  });

  it('downloads the same figures as a CSV file', async () => {
    lib.downloadCirculationStatistics.mockResolvedValue({ blob: new Blob(['x']), filename: 'circulation-2026-03-01-to-2026-03-31.csv' });
    renderPage();
    await screen.findByText('Circulation', { selector: 'dt' });
    fireEvent.click(screen.getByRole('button', { name: 'Download as CSV' }));
    const month = monthOf(today());
    await waitFor(() => expect(lib.downloadCirculationStatistics).toHaveBeenCalledWith('org-1', month.start, month.end));
    expect(await screen.findByText('Downloaded circulation-2026-03-01-to-2026-03-31.csv.')).toBeInTheDocument();

    lib.downloadCirculationStatistics.mockRejectedValueOnce(new Error('Server unavailable'));
    fireEvent.click(screen.getByRole('button', { name: 'Download as CSV' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not download the statistics: Server unavailable');
  });

  it('says when nothing happened, and when it could not count', async () => {
    const zero = { loans: 0, renewals: 0, circulation: 0, active_borrowers: 0 };
    lib.getCirculationStatistics.mockResolvedValueOnce({
      ...STATS,
      totals: { ...STATS.totals, ...zero, returns: 0, returned_late: 0, declared_lost: 0, declared_lost_automatically: 0, found: 0 },
      by_month: [], by_record_type: [], by_material_type: [], by_loan_type: [], by_location: [], by_category: [],
      by_channel: [], most_borrowed: [],
    });
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Nothing was lent, renewed or returned in this period' })).toBeInTheDocument();
  });

  it('says why it could not count', async () => {
    lib.getCirculationStatistics.mockRejectedValue(new Error('Permission denied'));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not count: Permission denied');
  });
});
