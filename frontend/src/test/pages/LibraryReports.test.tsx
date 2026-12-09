import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryReportsPage from '../../pages/library/LibraryReportsPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import { monthOf, today } from '../../lib/libraryDates';
import type { LibraryReport, LibraryReportDefinition, LibrarySavedReport } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryReports: vi.fn(),
    getLibraryReport: vi.fn(),
    downloadLibraryReport: vi.fn(),
    getShelvingLocations: vi.fn(),
    getLibrarySavedReports: vi.fn(),
    createLibrarySavedReport: vi.fn(),
    updateLibrarySavedReport: vi.fn(),
    deleteLibrarySavedReport: vi.fn(),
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

const EMPTY = { columns: [], sort: null, descending: false, filters: [] };
const SAVED: LibrarySavedReport = {
  saved_report_id: 's1', name: 'Added last month', report_key: 'copies-added', report_title: 'Copies added',
  period: 'last_month', period_label: 'Last month', start: null, end: null, location_id: 'loc-1', location: 'Main',
  min_days: null, kinds: [], view: { columns: ['title', 'added'], sort: 'added', descending: true, filters: [] },
  created_at: null, created_by: 'Jo Reed', updated_at: null, updated_by: 'Jo Reed',
};
const OVERDUE_SAVED: LibrarySavedReport = {
  ...SAVED, saved_report_id: 's2', name: 'Long overdue', report_key: 'overdue', report_title: 'Overdue loans',
  period: null, period_label: null, location_id: null, location: null, min_days: 30, view: EMPTY,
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
  lib.getLibrarySavedReports.mockResolvedValue({ items: [] });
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
    expect(screen.getAllByRole('term').map((t) => t.textContent)).toEqual(['Missing and lost copies', 'Copies added']);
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
    await waitFor(() => expect(lib.getLibraryReport).toHaveBeenCalledWith('org-1', 'overdue', { location_id: 'loc-1', min_days: 3, view: EMPTY }));
    const table = await within(section).findByRole('table');
    expect(within(table).getAllByRole('row').map((r) => r.textContent)).toEqual(['PatronTitleDays overdue', 'Okafor, AdaField guide5']);
    expect(section).toHaveTextContent('Out past their due date at 2026-12-03 10:00 (all locations). 3 rows; the first 1 shown, all of them in the files.');
    expect(section).toHaveTextContent('Days overdue are calendar days since the due day.');
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(within(section).getByRole('button', { name: 'PDF' }));
    await waitFor(() => expect(lib.downloadLibraryReport).toHaveBeenCalledWith('org-1', 'overdue', 'pdf', { location_id: 'loc-1', min_days: 3, view: EMPTY }));
    expect(await screen.findByText('Downloaded overdue-2026-12-03.pdf.')).toBeInTheDocument();
    lib.downloadLibraryReport.mockRejectedValueOnce(new Error('Server unavailable'));
    fireEvent.click(within(section).getByRole('button', { name: 'Excel' }));
    expect(await screen.findByText('Could not download the report: Server unavailable')).toBeInTheDocument();
  });

  it('asks for a period, and which copies', async () => {
    renderAt('/organizations/org-1/library/reports?report=patrons');
    const patrons = await screen.findByRole('region', { name: 'Patrons by category' });
    expect(within(patrons).getByLabelText('Period')).toHaveValue('this_month');
    expect(within(patrons).queryByLabelText('From')).not.toBeInTheDocument();
    fireEvent.click(within(patrons).getByRole('button', { name: 'Show the report' }));
    await waitFor(() => expect(lib.getLibraryReport).toHaveBeenCalledWith('org-1', 'patrons', { period: 'this_month', view: EMPTY }));
    fireEvent.change(within(patrons).getByLabelText('Period'), { target: { value: 'dates' } });
    const month = monthOf(today());
    expect(within(patrons).getByLabelText('From')).toHaveValue(month.start);
    fireEvent.change(within(patrons).getByLabelText('From'), { target: { value: '2026-12-31' } });
    fireEvent.change(within(patrons).getByLabelText('To'), { target: { value: '2026-12-01' } });
    fireEvent.click(within(patrons).getByRole('button', { name: 'Show the report' }));
    expect(await within(patrons).findByRole('alert')).toHaveTextContent('Choose a first day on or before the last day.');
    fireEvent.change(within(patrons).getByLabelText('From'), { target: { value: '2026-11-01' } });
    fireEvent.click(within(patrons).getByRole('button', { name: 'Show the report' }));
    await waitFor(() => expect(lib.getLibraryReport).toHaveBeenCalledWith('org-1', 'patrons', { start: '2026-11-01', end: '2026-12-01', view: EMPTY }));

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
    await waitFor(() => expect(lib.getLibraryReport).toHaveBeenLastCalledWith('org-1', 'missing', { kinds: ['withdrawn'], view: EMPTY }));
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

  it('chooses columns, their order, the sorting and filters, and sends them', async () => {
    const { container } = renderAt('/organizations/org-1/library/reports?report=overdue');
    const section = await screen.findByRole('region', { name: 'Overdue loans' });
    fireEvent.click(within(section).getByRole('button', { name: 'Show the report' }));
    await within(section).findByRole('table');
    const open = within(section).getByRole('button', { name: 'Choose columns, sorting and filters' });
    expect(open).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(open);
    fireEvent.click(within(section).getByRole('checkbox', { name: 'Patron' }));
    fireEvent.click(within(section).getByRole('button', { name: 'Move Days overdue up' }));
    fireEvent.change(within(section).getByLabelText('Sort by'), { target: { value: 'days_overdue' } });
    fireEvent.change(within(section).getByLabelText('Direction'), { target: { value: 'down' } });
    fireEvent.click(within(section).getByRole('button', { name: 'Add a filter' }));
    fireEvent.change(within(section).getByLabelText('Column'), { target: { value: 'title' } });
    fireEvent.change(within(section).getByLabelText('Value'), { target: { value: 'guide' } });
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(section).getByRole('button', { name: 'Show the report' }));
    await waitFor(() => expect(lib.getLibraryReport).toHaveBeenLastCalledWith('org-1', 'overdue', {
      view: { columns: ['days_overdue', 'title'], sort: 'days_overdue', descending: true,
        filters: [{ field: 'title', op: 'contains', value: 'guide' }] },
    }));
    fireEvent.click(within(section).getByRole('button', { name: 'Remove the filter on Title' }));
    expect(within(section).getByText('Every row, for now.')).toBeInTheDocument();
  });

  it('saves a report under a name, then shows the saved one', async () => {
    lib.createLibrarySavedReport.mockResolvedValue(OVERDUE_SAVED);
    renderAt('/organizations/org-1/library/reports?report=overdue');
    const section = await screen.findByRole('region', { name: 'Overdue loans' });
    fireEvent.change(within(section).getByLabelText('Overdue at least (days, optional)'), { target: { value: '30' } });
    const saveThis = within(section).getByRole('button', { name: 'Save this report' });
    saveThis.focus();
    fireEvent.click(saveThis);
    // The name field takes focus from the button it replaced, and gives it back.
    expect(within(section).getByLabelText('Name of the saved report')).toHaveFocus();
    fireEvent.click(within(section).getByRole('button', { name: 'Cancel' }));
    expect(within(section).getByRole('button', { name: 'Save this report' })).toHaveFocus();
    fireEvent.click(within(section).getByRole('button', { name: 'Save this report' }));
    fireEvent.click(within(section).getByRole('button', { name: 'Save' }));
    expect(await within(section).findByRole('alert')).toHaveTextContent('Give the saved report a name.');
    fireEvent.change(within(section).getByLabelText('Name of the saved report'), { target: { value: ' Long overdue ' } });
    lib.getLibrarySavedReports.mockResolvedValue({ items: [OVERDUE_SAVED] });
    fireEvent.click(within(section).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(lib.createLibrarySavedReport).toHaveBeenCalledWith('org-1', {
      view: EMPTY, location_id: null, min_days: 30, name: 'Long overdue', report_key: 'overdue',
    }));
    const saved = await screen.findByRole('region', { name: 'Long overdue' });
    expect(saved).toHaveTextContent('A saved overdue loans report.');
    const nav = screen.getByRole('navigation', { name: 'Saved reports' });
    expect(within(nav).getByRole('button', { name: 'Long overdue' })).toHaveAttribute('aria-current', 'page');
  });

  it('runs a saved report as saved, saves changes, and deletes it', async () => {
    lib.getLibrarySavedReports.mockResolvedValue({ items: [SAVED] });
    lib.updateLibrarySavedReport.mockResolvedValue({ ...SAVED, period: 'this_year' });
    lib.deleteLibrarySavedReport.mockResolvedValue({ message: 'Saved report deleted' });
    renderAt('/organizations/org-1/library/reports?saved=s1');
    const section = await screen.findByRole('region', { name: 'Added last month' });
    expect(section).toHaveTextContent('Last saved by Jo Reed.');
    expect(within(section).getByLabelText('Period')).toHaveValue('last_month');
    await waitFor(() => expect(within(section).getByLabelText('Location')).toHaveValue('loc-1'));
    fireEvent.click(within(section).getByRole('button', { name: 'Show the report' }));
    await waitFor(() => expect(lib.getLibraryReport).toHaveBeenCalledWith('org-1', 'copies-added', {
      period: 'last_month', location_id: 'loc-1', view: SAVED.view,
    }));
    fireEvent.change(within(section).getByLabelText('Period'), { target: { value: 'this_year' } });
    fireEvent.click(within(section).getByRole('button', { name: 'Save the changes' }));
    await waitFor(() => expect(lib.updateLibrarySavedReport).toHaveBeenCalledWith('org-1', 's1', {
      view: SAVED.view, period: 'this_year', start: null, end: null, location_id: 'loc-1',
    }));
    expect(await within(section).findByText('Saved the changes to Added last month.')).toBeInTheDocument();
    fireEvent.click(within(section).getByRole('button', { name: 'Delete this saved report' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(lib.deleteLibrarySavedReport).toHaveBeenCalledWith('org-1', 's1'));
  });

  it('lists only the saved reports of reports the user may run', async () => {
    grant(['library.view']);
    lib.getLibrarySavedReports.mockResolvedValue({ items: [SAVED, OVERDUE_SAVED] });
    renderAt();
    const nav = await screen.findByRole('navigation', { name: 'Saved reports' });
    expect(within(nav).getAllByRole('button').map((b) => b.textContent)).toEqual(['Added last month']);
  });

  it('says why the reports could not load', async () => {
    lib.getLibraryReports.mockRejectedValue(new Error('Permission denied'));
    renderAt();
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the reports: Permission denied');
  });
});
