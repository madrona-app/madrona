import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryPatronReadsPage from '../../pages/library/LibraryPatronReadsPage';
import PatronReads from '../../components/library/PatronReads';
import { keptText, timesText } from '../../components/library/readLogText';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { LibraryPatronRead } from '../../lib/api/library';
import { formatDayShort } from '../../lib/formatters';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryPatronReads: vi.fn(),
    getLibraryPatronReadStaff: vi.fn(),
    downloadLibraryPatronReads: vi.fn(),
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

const read = (id: string, extra: Partial<LibraryPatronRead> = {}): LibraryPatronRead => ({
  read_id: id, day: '2026-12-04', user_id: 'u1', by: 'Jo Reed', patron_id: 'p1', patron: 'Okafor, Ada',
  card_number: 'P-1', what: 'record', what_label: 'Their record', times: 1, ...extra,
});

function renderAt(path = '/organizations/org-1/library/patron-reads') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/patron-reads" element={<LibraryPatronReadsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryPatronReadStaff.mockResolvedValue({ items: [{ user_id: 'u1', name: 'Jo Reed' }, { user_id: 'u2', name: 'Sam Lee' }] });
  lib.getLibraryPatronReads.mockResolvedValue({
    items: [
      read('r1', { times: 3 }),
      read('r2', { day: '2026-12-01', by: null, user_id: null, what: 'loans', what_label: 'Their loans' }),
      read('r3', { day: '2026-11-30', patron_id: null, patron: null, card_number: null, what: 'list', what_label: 'The list of patrons' }),
    ],
    total: 3,
    kept_days: 365,
  });
  Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:x'), revokeObjectURL: vi.fn() });
});

describe('LibraryPatronReadsPage', () => {
  it('lists who saw whose details, by the day', async () => {
    const { container } = renderAt();
    const log = await screen.findByRole('region', { name: 'Who saw what' });
    await within(log).findAllByRole('rowheader');
    const rows = within(log).getAllByRole('row').slice(1);
    expect(rows.map((r) => [
      within(r).getByRole('rowheader').textContent, ...within(r).getAllByRole('cell').map((c) => c.textContent),
    ])).toEqual([
      ['Jo Reed', formatDayShort('2026-12-04'), 'Okafor, Ada (P-1)', 'Their record', '3 times'],
      ['A deleted user', formatDayShort('2026-12-01'), 'Okafor, Ada (P-1)', 'Their loans', 'Once'],
      ['Jo Reed', formatDayShort('2026-11-30'), 'A deleted patron', 'The list of patrons', 'Once'],
    ]);
    expect(within(rows[0]).getByRole('link', { name: 'Okafor, Ada (P-1)' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/p1');
    expect(log).toHaveTextContent('Each day is kept for a year.');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('filters by staff member, what and day, from the first page', async () => {
    renderAt('/organizations/org-1/library/patron-reads?patron=p1');
    const log = await screen.findByRole('region', { name: 'Who saw what' });
    await within(log).findByText("One patron's only.", { exact: false });
    await waitFor(() => expect(within(log).getByRole('option', { name: 'Sam Lee' })).toBeInTheDocument());
    fireEvent.change(within(log).getByLabelText('Staff member'), { target: { value: 'u2' } });
    fireEvent.change(within(log).getByLabelText('What'), { target: { value: 'loans' } });
    fireEvent.change(within(log).getByLabelText('From'), { target: { value: '2026-12-01' } });
    fireEvent.change(within(log).getByLabelText('To the end of'), { target: { value: '2026-12-04' } });
    await waitFor(() => expect(lib.getLibraryPatronReads).toHaveBeenLastCalledWith('org-1', {
      patron_id: 'p1', user_id: 'u2', what: 'loans', start: '2026-12-01', end: '2026-12-04', limit: 100, offset: 0,
    }));
    expect(within(log).getByRole('link', { name: "Everyone's" })).toHaveAttribute('href', '/organizations/org-1/library/patron-reads');
  });

  it('downloads what the filters find', async () => {
    lib.downloadLibraryPatronReads.mockResolvedValue({ blob: new Blob(['x']), filename: 'patron-reads-2026-12-05.csv' });
    renderAt();
    const log = await screen.findByRole('region', { name: 'Who saw what' });
    fireEvent.change(within(log).getByLabelText('What'), { target: { value: 'record' } });
    fireEvent.click(within(log).getByRole('button', { name: 'Download (CSV)' }));
    await waitFor(() => expect(lib.downloadLibraryPatronReads).toHaveBeenCalledWith('org-1', {
      patron_id: undefined, user_id: undefined, what: 'record', start: undefined, end: undefined,
    }));
    await waitFor(() => expect(URL.createObjectURL).toHaveBeenCalled());
  });

  it('says when nothing is there, and when the download fails', async () => {
    lib.getLibraryPatronReads.mockResolvedValue({ items: [], total: 0, kept_days: null });
    lib.downloadLibraryPatronReads.mockRejectedValue(new Error('Server down'));
    renderAt();
    const log = await screen.findByRole('region', { name: 'Who saw what' });
    expect(await within(log).findByText("No one has seen a patron's details yet.")).toBeInTheDocument();
    expect(log).toHaveTextContent('Each day is kept for good.');
    fireEvent.click(within(log).getByRole('button', { name: 'Download (CSV)' }));
    expect(await within(log).findByRole('alert')).toHaveTextContent('Server down');
  });

  it("is for the library's administrators", () => {
    grant(['library.view', 'library.patrons.view']);
    renderAt();
    expect(screen.getByText('Seeing this takes the permission to manage the library.')).toBeInTheDocument();
    expect(lib.getLibraryPatronReads).not.toHaveBeenCalled();
  });
});

describe('PatronReads', () => {
  function renderSection() {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <PatronReads orgId="org-1" patronId="p1" />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it("shows the latest of who saw the patron's details, linking to all of them", async () => {
    lib.getLibraryPatronReads.mockResolvedValue({ items: [read('r1', { times: 2 })], total: 40, kept_days: 30 });
    const { container } = renderSection();
    expect(await screen.findByRole('rowheader', { name: 'Jo Reed' })).toBeInTheDocument();
    expect(lib.getLibraryPatronReads).toHaveBeenCalledWith('org-1', { patron_id: 'p1', limit: 20 });
    expect(screen.getByText('Each day a member of staff', { exact: false })).toHaveTextContent('Each day is kept for 30 days.');
    expect(screen.getByRole('link', { name: 'All of them' })).toHaveAttribute('href', '/organizations/org-1/library/patron-reads?patron=p1');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('says when no one has', async () => {
    lib.getLibraryPatronReads.mockResolvedValue({ items: [], total: 0, kept_days: 365 });
    renderSection();
    expect(await screen.findByText('No one yet.')).toBeInTheDocument();
  });
});

describe('readLogText', () => {
  it('says how often and how long', () => {
    expect([timesText(1), timesText(2), timesText(1200)]).toEqual(['Once', '2 times', `${(1200).toLocaleString()} times`]);
    expect([keptText(365), keptText(730), keptText(1), keptText(30), keptText(null), keptText(undefined)]).toEqual([
      'Each day is kept for a year.', 'Each day is kept for 2 years.', 'Each day is kept for a day.',
      'Each day is kept for 30 days.', 'Each day is kept for good.', '',
    ]);
  });
});
