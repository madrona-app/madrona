import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryReportsPage from '../../pages/library/LibraryReportsPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import { monthOf, today } from '../../lib/libraryDates';
import type { LibraryReport, LibraryReportDefinition } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryReports: vi.fn(),
    getLibraryReport: vi.fn(),
    downloadLibraryReport: vi.fn(),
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

const def = (key: string, title: string, permission: string, params: LibraryReportDefinition['params']): LibraryReportDefinition => ({
  key, title, description: `About ${title.toLowerCase()}.`, permission, params,
});
const REPORTS = [
  def('overdue', 'Overdue loans', 'library.circulation.view', ['location', 'min_days']),
  def('patrons', 'Patrons by category', 'library.circulation.view', ['period']),
  def('missing', 'Missing and lost copies', 'library.view', ['location', 'kinds']),
  def('copies-added', 'Copies added', 'library.view', ['period', 'location']),
];
const OVERDUE: LibraryReport = {
  key: 'overdue', title: 'Overdue loans', subtitle: 'Out past their due date at 2026-12-03 10:00 (all locations)',
  columns: [{ field: 'patron', label: 'Patron' }, { field: 'title', label: 'Title' }, { field: 'days_overdue', label: 'Days overdue' }],
  rows: [{ patron: 'Okafor, Ada', title: 'Field guide', days_overdue: 5 }],
  total: 3, note: 'Days overdue are calendar days since the due day.',
};

function renderAt(path = '/organizations/org-1/library/reports') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/reports" element={<LibraryReportsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryReports.mockResolvedValue({ items: REPORTS });
  lib.getLibraryReport.mockResolvedValue(OVERDUE);
  lib.getShelvingLocations.mockResolvedValue({
    items: [{ location_id: 'loc-1', parent_id: null, name: 'Main', code: null, path: 'Main', depth: 0, notes: null } as never],
    total: 1,
  });
  Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:report'), revokeObjectURL: vi.fn() });
});

describe('LibraryReportsPage', () => {
  it('lists only the reports the user may run', async () => {
    grant(['library.view']);
    renderAt();
    const nav = await screen.findByRole('navigation', { name: 'Reports' });
    expect(within(nav).getAllByRole('button').map((b) => b.textContent)).toEqual(['Missing and lost copies', 'Copies added']);
    expect(screen.queryByRole('link', { name: 'circulation statistics' })).not.toBeInTheDocument();
    expect(screen.getByText('Choose a report.')).toBeInTheDocument();
  });

  it('shows a report for a location, then downloads it', async () => {
    lib.downloadLibraryReport.mockResolvedValue({ blob: new Blob(['x']), filename: 'overdue-2026-12-03.pdf' });
    const { container } = renderAt();
    fireEvent.click(await screen.findByRole('button', { name: 'Overdue loans' }));
    const section = screen.getByRole('region', { name: 'Overdue loans' });
    expect(section).toHaveTextContent('About overdue loans.');
    const location = within(section).getByLabelText('Location');
    await within(location).findByRole('option', { name: 'Main' });
    fireEvent.change(location, { target: { value: 'loc-1' } });
    fireEvent.change(within(section).getByLabelText('Overdue at least (days, optional)'), { target: { value: 'soon' } });
    fireEvent.click(within(section).getByRole('button', { name: 'Show the report' }));
    expect(await within(section).findByRole('alert')).toHaveTextContent('Enter a whole number of days, 1 to 3650');
    fireEvent.change(within(section).getByLabelText('Overdue at least (days, optional)'), { target: { value: '3' } });
    fireEvent.click(within(section).getByRole('button', { name: 'Show the report' }));
    await waitFor(() => expect(lib.getLibraryReport).toHaveBeenCalledWith('org-1', 'overdue', { location_id: 'loc-1', min_days: 3 }));
    const table = await within(section).findByRole('table');
    expect(within(table).getAllByRole('row').map((r) => r.textContent)).toEqual(['PatronTitleDays overdue', 'Okafor, AdaField guide5']);
    expect(section).toHaveTextContent('Out past their due date at 2026-12-03 10:00 (all locations). 3 rows; the first 1 shown, all of them in the files.');
    expect(section).toHaveTextContent('Days overdue are calendar days since the due day.');
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(within(section).getByRole('button', { name: 'PDF' }));
    await waitFor(() => expect(lib.downloadLibraryReport).toHaveBeenCalledWith('org-1', 'overdue', 'pdf', { location_id: 'loc-1', min_days: 3 }));
    expect(await screen.findByText('Downloaded overdue-2026-12-03.pdf.')).toBeInTheDocument();
    lib.downloadLibraryReport.mockRejectedValueOnce(new Error('Server unavailable'));
    fireEvent.click(within(section).getByRole('button', { name: 'Excel' }));
    expect(await screen.findByText('Could not download the report: Server unavailable')).toBeInTheDocument();
  });

  it('asks for a period, and which copies', async () => {
    renderAt('/organizations/org-1/library/reports?report=patrons');
    const patrons = await screen.findByRole('region', { name: 'Patrons by category' });
    const month = monthOf(today());
    expect(within(patrons).getByLabelText('From')).toHaveValue(month.start);
    fireEvent.change(within(patrons).getByLabelText('From'), { target: { value: '2026-12-31' } });
    fireEvent.change(within(patrons).getByLabelText('To'), { target: { value: '2026-12-01' } });
    fireEvent.click(within(patrons).getByRole('button', { name: 'Show the report' }));
    expect(await within(patrons).findByRole('alert')).toHaveTextContent('Choose a first day on or before the last day.');
    fireEvent.change(within(patrons).getByLabelText('From'), { target: { value: '2026-11-01' } });
    fireEvent.click(within(patrons).getByRole('button', { name: 'Show the report' }));
    await waitFor(() => expect(lib.getLibraryReport).toHaveBeenCalledWith('org-1', 'patrons', { start: '2026-11-01', end: '2026-12-01' }));

    fireEvent.click(screen.getByRole('button', { name: 'Missing and lost copies' }));
    const missing = screen.getByRole('region', { name: 'Missing and lost copies' });
    expect(within(missing).getByRole('checkbox', { name: 'Missing' })).toBeChecked();
    expect(within(missing).getByRole('checkbox', { name: 'Damaged' })).not.toBeChecked();
    fireEvent.click(within(missing).getByRole('checkbox', { name: 'Missing' }));
    fireEvent.click(within(missing).getByRole('checkbox', { name: 'Lost' }));
    fireEvent.click(within(missing).getByRole('button', { name: 'Show the report' }));
    expect(await within(missing).findByRole('alert')).toHaveTextContent('Choose at least one');
    fireEvent.click(within(missing).getByRole('checkbox', { name: 'Withdrawn' }));
    fireEvent.click(within(missing).getByRole('button', { name: 'Show the report' }));
    await waitFor(() => expect(lib.getLibraryReport).toHaveBeenLastCalledWith('org-1', 'missing', { kinds: ['withdrawn'] }));
  });

  it('says when there is nothing to report, or the report could not be made', async () => {
    lib.getLibraryReport.mockResolvedValueOnce({ ...OVERDUE, rows: [], total: 0 });
    renderAt('/organizations/org-1/library/reports?report=overdue');
    fireEvent.click(await screen.findByRole('button', { name: 'Show the report' }));
    expect(await screen.findByRole('heading', { name: 'Nothing to report' })).toBeInTheDocument();
    lib.getLibraryReport.mockRejectedValueOnce(new Error('Choose a period of ten years or less.'));
    fireEvent.change(screen.getByLabelText('Overdue at least (days, optional)'), { target: { value: '9' } });
    fireEvent.click(screen.getByRole('button', { name: 'Show the report' }));
    expect(await screen.findByText(/Could not make the report: Choose a period of ten years or less\./)).toBeInTheDocument();
  });

  it('says why the reports could not load', async () => {
    lib.getLibraryReports.mockRejectedValue(new Error('Permission denied'));
    renderAt();
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the reports: Permission denied');
  });
});
