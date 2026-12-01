import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryVisitsPage from '../../pages/library/LibraryVisitsPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import { today } from '../../lib/libraryDates';
import { formatDuration, localMoment, minutesBetween } from '../../components/library/visitTimes';
import type { LibraryVisit } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryVisits: vi.fn(),
    signInLibraryVisit: vi.fn(),
    signOutLibraryVisit: vi.fn(),
    signOutAllLibraryVisits: vi.fn(),
    deleteLibraryVisit: vi.fn(),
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

/** An ISO time today, an hour or so ago, so "left earlier" can be before now. */
const hoursAgo = (h: number) => new Date(Date.now() - h * 3600000).toISOString();

const visit = (id: string, name: string | null, extra: Partial<LibraryVisit> = {}): LibraryVisit => ({
  visit_id: id,
  patron: name ? { patron_id: `p-${id}`, display_name: name, card_number: `C-${id}`, expires_on: null, status: 'current', blocked: false } : null,
  signed_in_at: hoursAgo(1), signed_in_by: 'Desk', signed_out_at: null, signed_out_by: null, left_open: false, ...extra,
});

const ADA = visit('v1', 'Okafor, Ada');
const FORGOTTEN = visit('v2', 'Lund, Ben', { signed_in_at: '2026-11-03T19:00:00Z', left_open: true });
const DONE = visit('v3', null, { signed_in_at: '2026-12-01T14:00:00Z', signed_out_at: '2026-12-01T15:20:00Z' });

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/visits']}>
        <Routes>
          <Route path="/organizations/:orgId/library/visits" element={<LibraryVisitsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const region = (name: string) => screen.getByRole('region', { name });

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryVisits.mockImplementation(async (_org, params) => {
    const items = params?.signed_in ? [ADA, FORGOTTEN] : [ADA, DONE];
    return { items, total: items.length, limit: 500, offset: 0, signed_in_now: 2 };
  });
});

describe('visit times', () => {
  it('reads durations and typed times', () => {
    expect(minutesBetween('2026-12-01T14:00:00Z', '2026-12-01T15:20:00Z')).toBe(80);
    expect(formatDuration(45)).toBe('45 min');
    expect(formatDuration(120)).toBe('2 h');
    expect(formatDuration(80)).toBe('1 h 20 min');
    expect(new Date(localMoment('2026-12-01', '09:30')).getHours()).toBe(9);
  });
});

describe('LibraryVisitsPage', () => {
  it('shows who is in now and the day’s register', async () => {
    const { container } = renderPage();
    expect(await screen.findByText('2 in the reading room now')).toBeInTheDocument();
    const inNow = within(region('In the reading room now')).getByRole('table');
    const ada = within(inNow).getByRole('rowheader', { name: /Okafor, Ada/ }).closest('tr')!;
    expect(within(ada).getAllByRole('button').map((b) => b.textContent)).toEqual(['Sign out', 'Left earlier…', 'Delete']);
    const ben = within(inNow).getByRole('rowheader', { name: /Lund, Ben/ }).closest('tr')!;
    expect(ben).toHaveTextContent('Not signed out that day: give the time they left');
    expect(within(ben).getAllByRole('button').map((b) => b.textContent)).toEqual(['Left earlier…', 'Delete']);
    expect(lib.getLibraryVisits).toHaveBeenCalledWith('org-1', { signed_in: true, limit: 500 });
    expect(lib.getLibraryVisits).toHaveBeenCalledWith('org-1', { day: today(), limit: 500 });

    const day = within(screen.getByRole('region', { name: /^The register for/ })).getByRole('table');
    const gone = within(day).getByRole('rowheader', { name: 'A deleted patron' }).closest('tr')!;
    expect(gone).toHaveTextContent('1 h 20 min');
    expect(within(day).getByRole('rowheader', { name: /Okafor, Ada/ }).closest('tr')).toHaveTextContent('Still signed in');
    expect(within(day).getByRole('link', { name: 'Okafor, Ada' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/p-v1');
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.change(screen.getByLabelText('Day'), { target: { value: '2026-11-03' } });
    await waitFor(() => expect(lib.getLibraryVisits).toHaveBeenLastCalledWith('org-1', { day: '2026-11-03', limit: 500 }));
  });

  it('signs a patron in by card, and says why one was refused', async () => {
    lib.signInLibraryVisit.mockRejectedValueOnce(new Error('Okafor, Ada is blocked until the block is lifted, so they can’t be signed in.'));
    lib.signInLibraryVisit.mockResolvedValueOnce(ADA);
    renderPage();
    const form = await screen.findByRole('form', { name: 'Sign a patron in' });
    fireEvent.click(within(form).getByRole('button', { name: 'Sign in' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the patron’s card number.');
    fireEvent.change(within(form).getByLabelText('Card number'), { target: { value: ' R-100 ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Sign in' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('so they can’t be signed in');
    fireEvent.click(within(form).getByRole('button', { name: 'Sign in' }));
    await waitFor(() => expect(lib.signInLibraryVisit).toHaveBeenLastCalledWith('org-1', { card_number: 'R-100' }));
    expect(await screen.findByText('Signed in: Okafor, Ada.')).toBeInTheDocument();
    expect(within(form).getByLabelText('Card number')).toHaveValue('');
  });

  it('signs out now, at the time they left, and everyone at closing', async () => {
    lib.signOutLibraryVisit.mockResolvedValue({ ...ADA, signed_out_at: new Date().toISOString() });
    lib.signOutAllLibraryVisits.mockResolvedValue({ signed_out: 2 });
    renderPage();
    const inNow = await within(await screen.findByRole('region', { name: 'In the reading room now' })).findByRole('table');
    fireEvent.click(within(inNow).getByRole('button', { name: 'Sign out Okafor, Ada' }));
    await waitFor(() => expect(lib.signOutLibraryVisit).toHaveBeenCalledWith('org-1', 'v1', null));
    expect(await screen.findByText('Signed out: Okafor, Ada.')).toBeInTheDocument();

    fireEvent.click(within(inNow).getByRole('button', { name: 'Left earlier: Lund, Ben' }));
    const dialog = await screen.findByRole('dialog', { name: 'When did Lund, Ben leave?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Sign out' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Enter the time they left.');
    fireEvent.change(within(dialog).getByLabelText('Left at'), { target: { value: '00:01' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Sign out' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('choose a later time');
    fireEvent.change(within(dialog).getByLabelText('Left at'), { target: { value: '23:30' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Sign out' }));
    await waitFor(() => expect(lib.signOutLibraryVisit).toHaveBeenLastCalledWith('org-1', 'v2', localMoment('2026-11-03', '23:30')));

    fireEvent.click(screen.getByRole('button', { name: 'Sign everyone out' }));
    const confirm = await screen.findByRole('dialog', { name: 'Sign everyone out?' });
    expect(confirm).toHaveTextContent('The 2 patrons still signed in are signed out now');
    fireEvent.click(within(confirm).getByRole('button', { name: 'Sign everyone out' }));
    await waitFor(() => expect(lib.signOutAllLibraryVisits).toHaveBeenCalledWith('org-1'));
    expect(await screen.findByText('Signed out 2 patrons.')).toBeInTheDocument();
  });

  it('asks before deleting a sign-in made by mistake', async () => {
    lib.deleteLibraryVisit.mockResolvedValue({ message: 'Sign-in deleted' });
    renderPage();
    const inNow = await within(await screen.findByRole('region', { name: 'In the reading room now' })).findByRole('table');
    fireEvent.click(within(inNow).getByRole('button', { name: 'Delete the sign-in for Okafor, Ada' }));
    const confirm = await screen.findByRole('dialog', { name: 'Delete this sign-in?' });
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete sign-in' }));
    await waitFor(() => expect(lib.deleteLibraryVisit).toHaveBeenCalledWith('org-1', 'v1'));
    expect(await screen.findByText('Deleted the sign-in for Okafor, Ada.')).toBeInTheDocument();
  });

  it('shows the register, without signing anyone in or out, to someone who may only look', async () => {
    grant(['library.circulation.view']);
    renderPage();
    const inNow = await within(await screen.findByRole('region', { name: 'In the reading room now' })).findByRole('table');
    expect(screen.queryByRole('form')).not.toBeInTheDocument();
    expect(within(inNow).queryByRole('button')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Sign everyone out' })).not.toBeInTheDocument();
    // Without patron permissions, names are not links.
    expect(within(inNow).queryByRole('link')).not.toBeInTheDocument();
  });

  it('says when no one is in, and why the register could not load', async () => {
    lib.getLibraryVisits.mockImplementation(async (_org, params) => {
      if (params?.signed_in) return { items: [], total: 0, limit: 500, offset: 0, signed_in_now: 0 };
      throw new Error('Permission denied');
    });
    renderPage();
    expect(await screen.findByText('No one is signed in.')).toBeInTheDocument();
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the register: Permission denied');
    expect(screen.queryByRole('button', { name: 'Sign everyone out' })).not.toBeInTheDocument();
  });
});
