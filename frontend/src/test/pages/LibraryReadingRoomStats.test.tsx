import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryReadingRoomStatsPage from '../../pages/library/LibraryReadingRoomStatsPage';
import * as libraryApi from '../../lib/api/library';
import { checkA11y } from '../a11y';
import { formatMonth, monthOf, yearOf } from '../../lib/libraryDates';
import type { ReadingRoomStatistics } from '../../lib/api/library';

vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return { ...actual, getReadingRoomStatistics: vi.fn() };
});

const lib = vi.mocked(libraryApi);

const STATS: ReadingRoomStatistics = {
  start: '2026-11-01',
  end: '2026-11-30',
  timezone: 'America/New_York',
  totals: {
    checkouts: 7, user_days: 5, unique_users: 3, usage_hours: 5.75, user_hours: 2.5, days_open: 4, still_out: 1,
    sign_ins: 4, still_signed_in: 1, average_visit_minutes: 50, user_days_per_user: 1.67,
    internal_users: 1, external_users: 2, registered_users: 3, new_registrations: 2, returning_users: 1,
    requests_placed: 4, requests_finished: 2, requests_cancelled: 1,
    checkouts_per_user_day: 1.4, user_days_per_day_open: 1.25, average_use_minutes: 58,
  },
  by_month: [{ month: '2026-11', checkouts: 7, user_days: 5, unique_users: 3, usage_hours: 5.75, user_hours: 2.5 }],
  by_category: [
    { category_id: 'c1', category_name: 'Staff', associated: true, patron_deleted: false, checkouts: 3, user_days: 2, unique_users: 1, usage_hours: 3.75, user_hours: 2 },
    { category_id: null, category_name: null, associated: false, patron_deleted: false, checkouts: 3, user_days: 2, unique_users: 1, usage_hours: 2, user_hours: 0.5 },
    { category_id: null, category_name: null, associated: false, patron_deleted: true, checkouts: 1, user_days: 1, unique_users: 1, usage_hours: 0, user_hours: 0 },
  ],
  by_location: [
    { location_id: 'l1', location_path: 'Main, Vault', copy_deleted: false, checkouts: 6 },
    { location_id: null, location_path: null, copy_deleted: true, checkouts: 1 },
  ],
  most_used: [{ bib_record_id: 'r1', title: 'Atlas', checkouts: 3, unique_users: 1 }],
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/requests/statistics']}>
        <Routes>
          <Route path="/organizations/:orgId/library/requests/statistics" element={<LibraryReadingRoomStatsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  // Only the clock: timers stay real for the queries.
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 10, 15, 12, 0));
  lib.getReadingRoomStatistics.mockResolvedValue(STATS);
});
afterEach(() => vi.useRealTimers());

describe('periods', () => {
  it('runs whole months and years, from any day in them', () => {
    expect(monthOf('2026-11-15')).toEqual({ start: '2026-11-01', end: '2026-11-30' });
    expect(monthOf('2026-03-31', -1)).toEqual({ start: '2026-02-01', end: '2026-02-28' });
    expect(monthOf('2026-01-10', -1)).toEqual({ start: '2025-12-01', end: '2025-12-31' });
    expect(monthOf('2024-02-02')).toEqual({ start: '2024-02-01', end: '2024-02-29' });
    expect(yearOf('2026-11-15', -1)).toEqual({ start: '2025-01-01', end: '2025-12-31' });
    expect(formatMonth('2026-11', 'en-US')).toBe('November 2026');
  });
});

describe('LibraryReadingRoomStatsPage', () => {
  it('shows this month’s measures and tables', async () => {
    const { container } = renderPage();
    await waitFor(() => expect(lib.getReadingRoomStatistics).toHaveBeenCalledWith('org-1', '2026-11-01', '2026-11-30'));
    const userDays = await screen.findByText('User days', { selector: 'dt' });
    expect(userDays.parentElement).toHaveTextContent('User days5On 4 days; 1.67 per user');
    expect(screen.getByText('User hours', { selector: 'dt' }).parentElement).toHaveTextContent(
      'User hours2.5From 4 sign-ins; 50 minutes a visit on average; 1 still signed in, not counted',
    );
    expect(screen.getByText('Checkouts', { selector: 'dt' }).parentElement).toHaveTextContent('71.4 per user day');
    expect(screen.getByText('Usage hours', { selector: 'dt' }).parentElement).toHaveTextContent(
      '5.7558 minutes on average; 1 still out, not counted',
    );
    expect(screen.getByText('Unique users', { selector: 'dt' }).parentElement).toHaveTextContent('31 internal, 2 external');
    expect(screen.getByText('Registered users', { selector: 'dt' }).parentElement).toHaveTextContent('32 new; 1 returning user');
    expect(screen.getByText('Requests placed', { selector: 'dt' }).parentElement).toHaveTextContent('42 finished, 1 cancelled');
    expect(screen.getByText(/America\/New_York time/)).toBeInTheDocument();

    const months = within(screen.getByRole('region', { name: 'By month' })).getByRole('table');
    expect(within(months).getByRole('rowheader', { name: 'November 2026' }).closest('tr')).toHaveTextContent('November 202652.575.753');
    const categories = within(screen.getByRole('region', { name: 'By patron category' })).getByRole('table');
    expect(within(categories).getAllByRole('rowheader').map((h) => h.textContent)).toEqual(['Staff', 'No category', 'Deleted patrons']);
    expect(within(categories).getByRole('rowheader', { name: 'Staff' }).closest('tr')).toHaveTextContent('StaffInternal12233.75');
    const locations = within(screen.getByRole('region', { name: 'Checkouts by location' })).getByRole('table');
    expect(within(locations).getAllByRole('rowheader').map((h) => h.textContent)).toEqual(['Main, Vault', 'Deleted copies']);
    const used = within(screen.getByRole('region', { name: 'Most used' })).getByRole('table');
    expect(within(used).getByRole('link', { name: 'Atlas' })).toHaveAttribute('href', '/organizations/org-1/library/r1');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('changes the period, and refuses one that ends before it starts', async () => {
    renderPage();
    await screen.findByText('User days', { selector: 'dt' });
    fireEvent.change(screen.getByLabelText('Period'), { target: { value: 'last-year' } });
    await waitFor(() => expect(lib.getReadingRoomStatistics).toHaveBeenLastCalledWith('org-1', '2025-01-01', '2025-12-31'));
    fireEvent.change(screen.getByLabelText('Period'), { target: { value: 'last-month' } });
    await waitFor(() => expect(lib.getReadingRoomStatistics).toHaveBeenLastCalledWith('org-1', '2026-10-01', '2026-10-31'));
    fireEvent.change(screen.getByLabelText('Period'), { target: { value: 'custom' } });
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-09-15' } });
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-10-15' } });
    await waitFor(() => expect(lib.getReadingRoomStatistics).toHaveBeenLastCalledWith('org-1', '2026-09-15', '2026-10-15'));
    const calls = lib.getReadingRoomStatistics.mock.calls.length;
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-09-01' } });
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a first day on or before the last day.');
    expect(lib.getReadingRoomStatistics).toHaveBeenCalledTimes(calls);
  });

  it('says when no one came', async () => {
    lib.getReadingRoomStatistics.mockResolvedValue({
      ...STATS,
      totals: {
        ...STATS.totals, checkouts: 0, user_days: 0, unique_users: 0, usage_hours: 0, user_hours: 0, sign_ins: 0,
        still_signed_in: 0, checkouts_per_user_day: null, average_use_minutes: null, average_visit_minutes: null,
        user_days_per_day_open: null, user_days_per_user: null, still_out: 0,
      },
      by_month: [], by_category: [], by_location: [], most_used: [],
    });
    renderPage();
    expect(await screen.findByRole('heading', { name: 'No one signed in or was handed anything in this period' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'By month' })).not.toBeInTheDocument();
  });

  it('shows visits when nothing was handed out', async () => {
    lib.getReadingRoomStatistics.mockResolvedValue({
      ...STATS,
      totals: { ...STATS.totals, checkouts: 0, usage_hours: 0, checkouts_per_user_day: null, average_use_minutes: null, still_out: 0 },
      by_location: [], most_used: [],
    });
    renderPage();
    expect(await screen.findByRole('region', { name: 'By month' })).toBeInTheDocument();
    for (const name of ['Checkouts by location', 'Most used']) {
      expect(within(screen.getByRole('region', { name })).getByText('Nothing was handed out.')).toBeInTheDocument();
    }
    expect(screen.getByRole('link', { name: 'sign-in register' })).toHaveAttribute('href', '/organizations/org-1/library/visits');
  });

  it('says why it could not count', async () => {
    lib.getReadingRoomStatistics.mockRejectedValue(new Error('Permission denied'));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not count: Permission denied');
  });
});
