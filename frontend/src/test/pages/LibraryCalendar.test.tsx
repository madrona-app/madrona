import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryCalendarPage from '../../pages/library/LibraryCalendarPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import { closedWeekdaysText, listOf, monthWeeks } from '../../components/library/calendarText';
import { addDays, daysBetween, isoWeekday } from '../../lib/libraryDates';
import type { LibraryCalendar, LibraryCalendarDay, LibraryClosure } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryCalendar: vi.fn(),
    getLibraryCalendarDays: vi.fn(),
    setClosedWeekdays: vi.fn(),
    createLibraryClosure: vi.fn(),
    updateLibraryClosure: vi.fn(),
    deleteLibraryClosure: vi.fn(),
    moveLoansOffClosedDays: vi.fn(),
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

const closure = (id: string, name: string, extra: Partial<LibraryClosure> = {}): LibraryClosure => ({
  closure_id: id, name, starts_on: '2026-12-25', ends_on: '2026-12-25', every_year: false,
  next_starts_on: '2026-12-25', next_ends_on: '2026-12-25', created_at: null, updated_at: null, ...extra,
});
const CHRISTMAS = closure('c1', 'Christmas Day', { every_year: true });
const STOCKTAKING = closure('c2', 'Stocktaking', { starts_on: '2026-11-30', ends_on: '2026-12-04', next_starts_on: '2026-11-30', next_ends_on: '2026-12-04' });
const FLOOD = closure('c3', 'Flood', { starts_on: '2026-06-01', ends_on: '2026-06-03', next_starts_on: null, next_ends_on: null });

const CALENDAR: LibraryCalendar = {
  closed_weekdays: [7],
  closures: [STOCKTAKING, CHRISTMAS, FLOOD],
  loans_due_on_closed_days: 3,
  today: '2026-12-02',
  time_zone: 'America/New_York',
};

function daysOf(start: string, end: string): LibraryCalendarDay[] {
  const out: LibraryCalendarDay[] = [];
  for (let d = start; d <= end; d = addDays(d, 1)) {
    const because = d === '2026-12-25' ? 'Christmas Day' : isoWeekday(d) === 7 ? 'Closed on Sundays' : null;
    out.push({ date: d, open: because === null, closed_because: because });
  }
  return out;
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/calendar']}>
        <Routes>
          <Route path="/organizations/:orgId/library/calendar" element={<LibraryCalendarPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryCalendar.mockResolvedValue(CALENDAR);
  lib.getLibraryCalendarDays.mockImplementation(async (_org, from, to) => ({ items: daysOf(from, to) }));
});

describe('calendar words and weeks', () => {
  it('lists, names weekdays and lays out a month Monday first', () => {
    expect(listOf(['a'])).toBe('a');
    expect(listOf(['a', 'b', 'c'])).toBe('a, b and c');
    expect(closedWeekdaysText([7, 6])).toBe('Closed on Saturdays and Sundays');
    expect(closedWeekdaysText([])).toBe('Open every day of the week');
    // December 2026 starts on a Tuesday and ends on a Thursday.
    const { start, end, weeks } = monthWeeks('2026-12-15');
    expect([start, end, weeks.length]).toEqual(['2026-12-01', '2026-12-31', 5]);
    expect(weeks[0]).toEqual([null, '2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04', '2026-12-05', '2026-12-06']);
    expect(weeks[4]).toEqual(['2026-12-28', '2026-12-29', '2026-12-30', '2026-12-31', null, null, null]);
    expect(daysBetween('2026-12-24', '2027-01-02')).toBe(9);
    expect(isoWeekday('2026-12-27')).toBe(7);
  });
});

describe('LibraryCalendarPage', () => {
  it('shows the weekdays, the closures and the month, and is accessible', async () => {
    const { container } = renderPage();
    const week = await screen.findByRole('form', { name: 'Weekdays the library is closed' });
    expect(within(week).getByLabelText('Sunday')).toBeChecked();
    expect(within(week).getByLabelText('Saturday')).not.toBeChecked();
    const closures = within(screen.getByRole('region', { name: 'Closures' })).getByRole('table');
    const rows = within(closures).getAllByRole('row').slice(1);
    expect(rows.map((r) => within(r).getByRole('rowheader').textContent)).toEqual(['Stocktaking', 'Christmas Day', 'Flood']);
    expect(rows[0]).toHaveTextContent(/Now, to/);
    expect(rows[1]).toHaveTextContent('Every year');
    expect(rows[2]).toHaveTextContent('Over');
    expect(screen.getByText('America/New_York time')).toBeInTheDocument();
    const month = await screen.findByRole('table', { name: /December 2026/ });
    await within(month).findByText('Christmas Day');
    expect(within(month).getAllByText('Closed on Sundays')).toHaveLength(4);
    expect(within(month).getByText('(today)')).toBeInTheDocument();
    expect(lib.getLibraryCalendarDays).toHaveBeenCalledWith('org-1', '2026-12-01', '2026-12-31');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('moves between months', async () => {
    renderPage();
    await screen.findByRole('table', { name: /December 2026/ });
    fireEvent.click(screen.getByRole('button', { name: 'The month after' }));
    expect(await screen.findByRole('table', { name: /January 2027/ })).toBeInTheDocument();
    expect(lib.getLibraryCalendarDays).toHaveBeenLastCalledWith('org-1', '2027-01-01', '2027-01-31');
    fireEvent.click(screen.getByRole('button', { name: 'The month before' }));
    fireEvent.click(screen.getByRole('button', { name: 'The month before' }));
    expect(await screen.findByRole('table', { name: /November 2026/ })).toBeInTheDocument();
  });

  it('saves the weekdays, and keeps one day open', async () => {
    lib.setClosedWeekdays.mockResolvedValue({ ...CALENDAR, closed_weekdays: [6, 7] });
    renderPage();
    const week = await screen.findByRole('form', { name: 'Weekdays the library is closed' });
    fireEvent.click(within(week).getByLabelText('Saturday'));
    fireEvent.click(within(week).getByRole('button', { name: 'Save weekdays' }));
    await waitFor(() => expect(lib.setClosedWeekdays).toHaveBeenCalledWith('org-1', [6, 7]));
    expect(await screen.findByText('Saved. Closed on Saturdays and Sundays.')).toBeInTheDocument();
    for (const day of ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']) fireEvent.click(within(week).getByLabelText(day));
    fireEvent.click(within(week).getByRole('button', { name: 'Save weekdays' }));
    expect(await within(week).findByRole('alert')).toHaveTextContent('open on at least one day');
    expect(lib.setClosedWeekdays).toHaveBeenCalledTimes(1);
  });

  it('adds, changes and deletes closures', async () => {
    lib.createLibraryClosure.mockResolvedValue(closure('c4', 'Winter break'));
    lib.updateLibraryClosure.mockResolvedValue({ ...CHRISTMAS, name: 'Christmas' });
    lib.deleteLibraryClosure.mockResolvedValue({ message: 'Closure deleted' });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Add a closure' }));
    const form = screen.getByRole('form', { name: 'Add a closure' });
    const save = () => fireEvent.click(within(form).getByRole('button', { name: 'Save closure' }));
    save();
    expect(await within(form).findByRole('alert')).toHaveTextContent('Give the closure a name');
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: ' Winter break ' } });
    save();
    expect(await within(form).findByRole('alert')).toHaveTextContent('Choose the first day');
    fireEvent.change(within(form).getByLabelText('First day'), { target: { value: '2026-12-24' } });
    fireEvent.change(within(form).getByLabelText('Last day (optional)'), { target: { value: '2026-12-20' } });
    save();
    expect(await within(form).findByRole('alert')).toHaveTextContent('on or after the first');
    fireEvent.change(within(form).getByLabelText('Last day (optional)'), { target: { value: '2027-12-24' } });
    fireEvent.click(within(form).getByLabelText(/Every year/));
    save();
    expect(await within(form).findByRole('alert')).toHaveTextContent('less than a year');
    fireEvent.change(within(form).getByLabelText('Last day (optional)'), { target: { value: '2027-01-02' } });
    save();
    await waitFor(() => expect(lib.createLibraryClosure).toHaveBeenCalledWith('org-1', {
      name: 'Winter break', starts_on: '2026-12-24', ends_on: '2027-01-02', every_year: true,
    }));
    expect(await screen.findByText('Saved the closure Winter break.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Change Christmas Day' }));
    const change = screen.getByRole('form', { name: 'Change Christmas Day' });
    expect(within(change).getByLabelText('Last day (optional)')).toHaveValue('');
    fireEvent.change(within(change).getByLabelText('Name'), { target: { value: 'Christmas' } });
    fireEvent.click(within(change).getByRole('button', { name: 'Save closure' }));
    await waitFor(() => expect(lib.updateLibraryClosure).toHaveBeenCalledWith('org-1', 'c1', {
      name: 'Christmas', starts_on: '2026-12-25', ends_on: '2026-12-25', every_year: true,
    }));

    fireEvent.click(await screen.findByRole('button', { name: 'Delete Flood' }));
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'Delete Flood?' })).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(lib.deleteLibraryClosure).toHaveBeenCalledWith('org-1', 'c3'));
    expect(await screen.findByText('Deleted the closure Flood.')).toBeInTheDocument();
  });

  it('moves loans due on closed days when asked', async () => {
    lib.moveLoansOffClosedDays.mockResolvedValue({ moved: 3 });
    renderPage();
    expect(await screen.findByText(/3 open loans are due on a day the library is closed/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Move to the next open day' }));
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'Move 3 loans?' })).getByRole('button', { name: 'Move them' }));
    await waitFor(() => expect(lib.moveLoansOffClosedDays).toHaveBeenCalledWith('org-1'));
    expect(await screen.findByText('Moved 3 loans to the next open day.')).toBeInTheDocument();
  });

  it('only shows the calendar to those who cannot change it', async () => {
    grant(['library.view', 'library.circulation.view']);
    renderPage();
    expect(await screen.findByText('Closed on Sundays.')).toBeInTheDocument();
    expect(screen.queryByRole('form', { name: 'Weekdays the library is closed' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add a closure' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Change|Delete/ })).not.toBeInTheDocument();
    expect(screen.getByText(/3 open loans are due/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Move to the next open day' })).not.toBeInTheDocument();
  });

  it('says when the calendar cannot be loaded', async () => {
    lib.getLibraryCalendar.mockRejectedValue(new Error('Forbidden'));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the calendar: Forbidden');
  });
});
