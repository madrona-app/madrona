import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibrarySharingPage from '../../pages/library/LibrarySharingPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { LibraryDisclosure, LibraryRecipient } from '../../lib/api/library';
import { formatDateTime, formatDayShort } from '../../lib/formatters';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryRecipients: vi.fn(),
    addLibraryRecipient: vi.fn(),
    updateLibraryRecipient: vi.fn(),
    removeLibraryRecipient: vi.fn(),
    getLibraryDisclosures: vi.fn(),
    exportLibraryPatrons: vi.fn(),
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

const recipient = (id: string, name: string, extra: Partial<LibraryRecipient> = {}): LibraryRecipient => ({
  recipient_id: id, name, purpose: `What ${name} does`, contact: null, is_active: true, consenting: 0, accounts: [],
  in_use: false, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z', ...extra,
});

const ILL = recipient('r1', 'State ILL', { consenting: 12, accounts: ['ILL proxy'], in_use: true, contact: 'ill@example.org' });
const OLD = recipient('r2', 'Old consortium', { is_active: false, in_use: true });
const NEW = recipient('r3', 'Notice printer');

const entry = (id: string, extra: Partial<LibraryDisclosure> = {}): LibraryDisclosure => ({
  disclosure_id: id, at: '2026-12-02T15:00:00Z', channel: 'sip2', recipient_id: 'r1', recipient: 'State ILL',
  account: 'ILL proxy', by: null, patron_id: 'p1', patron: 'Okafor, Ada', card_number: 'P-1', patrons: 1,
  what: 'Patron information', ...extra,
});

function renderAt(path = '/organizations/org-1/library/sharing') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/sharing" element={<LibrarySharingPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryRecipients.mockResolvedValue({ items: [ILL, NEW, OLD] });
  lib.getLibraryDisclosures.mockResolvedValue({
    items: [
      entry('d1', { on: '2026-12-02' }),
      entry('d2', { channel: 'export', recipient_id: null, recipient: null, account: null, by: 'Jo Reed', patron_id: null,
        patron: null, card_number: null, patrons: 230, what: 'Patrons file (CSV)' }),
      entry('d3', { patron_id: null, patron: null, card_number: null, what: 'Check out' }),
    ],
    total: 3,
  });
  Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:x'), revokeObjectURL: vi.fn() });
});

const section = (name: string) => screen.findByRole('region', { name });

describe('LibrarySharingPage', () => {
  it('lists the organizations and the log of what went where', async () => {
    const { container } = renderAt();
    const orgs = await section('Organizations');
    const ill = (await within(orgs).findByText('State ILL')).closest('li') as HTMLElement;
    expect(ill).toHaveTextContent('What State ILL does');
    expect(ill).toHaveTextContent('12 patrons agree · Runs ILL proxy');
    expect(within(ill).queryByRole('button', { name: 'Remove State ILL' })).not.toBeInTheDocument();
    expect(within(orgs).getByText('Out of use: nothing goes to it')).toBeInTheDocument();
    expect(within(orgs).getByRole('button', { name: 'Remove Notice printer' })).toBeInTheDocument();

    const log = await section('What went where');
    const rows = within(log).getAllByRole('row').slice(1);
    expect(rows.map((r) => within(r).getAllByRole('cell').map((c) => c.textContent).slice(1))).toEqual([
      ['State ILL, through ILL proxy', 'Okafor, Ada (P-1)'],
      ["Downloaded by Jo Reed for the library's own use", '230 patrons'],
      ['State ILL, through ILL proxy', 'A patron since deleted'],
    ]);
    // Over SIP2, the library's day (logged by the day); a download, its moment.
    expect(rows.map((r) => within(r).getAllByRole('cell')[0].textContent)).toEqual([
      formatDayShort('2026-12-02'), formatDateTime('2026-12-02T15:00:00Z'), formatDateTime('2026-12-02T15:00:00Z'),
    ]);
    expect(within(rows[0]).getByRole('link', { name: 'Okafor, Ada (P-1)' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/p1');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('adds one, saying what it gets patron data for', async () => {
    lib.addLibraryRecipient.mockResolvedValue(recipient('r4', 'Consortium'));
    renderAt();
    const orgs = await section('Organizations');
    const add = within(orgs).getByRole('button', { name: 'Add an organization' });
    add.focus();
    fireEvent.click(add);
    const form = within(orgs).getByRole('form', { name: 'Add an organization' });
    expect(within(form).getByLabelText('Organization')).toHaveFocus();
    fireEvent.change(within(form).getByLabelText('Organization'), { target: { value: 'Consortium' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    expect(within(form).getByRole('alert')).toHaveTextContent('Give its name and what it gets patron data for.');
    fireEvent.change(within(form).getByLabelText('What it gets patron data for'), { target: { value: 'The union catalog' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(lib.addLibraryRecipient).toHaveBeenCalledWith('org-1', {
      name: 'Consortium', purpose: 'The union catalog', contact: null,
    }));
    await waitFor(() => expect(within(orgs).queryByRole('form')).not.toBeInTheDocument());
    expect(within(orgs).getByRole('button', { name: 'Add an organization' })).toHaveFocus();
  });

  it('changes one, takes it out of use, removes one nothing names', async () => {
    lib.updateLibraryRecipient.mockResolvedValue(ILL);
    lib.removeLibraryRecipient.mockResolvedValue({ message: 'Removed' });
    renderAt();
    const orgs = await section('Organizations');
    await within(orgs).findByText('State ILL');
    const change = within(orgs).getByRole('button', { name: 'Change State ILL' });
    change.focus();
    fireEvent.click(change);
    const form = within(orgs).getByRole('form', { name: 'Change State ILL' });
    expect(within(form).getByLabelText('Organization')).toHaveFocus();
    expect(within(form).getByLabelText('Who answers for it there (optional)')).toHaveValue('ill@example.org');
    fireEvent.change(within(form).getByLabelText('Organization'), { target: { value: 'Statewide ILL' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(lib.updateLibraryRecipient).toHaveBeenCalledWith('org-1', 'r1', {
      name: 'Statewide ILL', purpose: 'What State ILL does', contact: 'ill@example.org',
    }));
    // Saved: focus is back on that organization's Change button.
    await waitFor(() => expect(within(orgs).getByRole('button', { name: 'Change State ILL' })).toHaveFocus());
    fireEvent.click(within(orgs).getByRole('button', { name: 'Take out of use: State ILL' }));
    await waitFor(() => expect(lib.updateLibraryRecipient).toHaveBeenLastCalledWith('org-1', 'r1', { is_active: false }));
    fireEvent.click(within(orgs).getByRole('button', { name: 'Put back in use: Old consortium' }));
    await waitFor(() => expect(lib.updateLibraryRecipient).toHaveBeenLastCalledWith('org-1', 'r2', { is_active: true }));
    fireEvent.click(within(orgs).getByRole('button', { name: 'Remove Notice printer' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(lib.removeLibraryRecipient).toHaveBeenCalledWith('org-1', 'r3'));
  });

  it('downloads the patrons who agree to one, and says when that fails', async () => {
    lib.exportLibraryPatrons.mockResolvedValueOnce({ blob: new Blob(['x']), filename: 'patrons.csv' });
    lib.exportLibraryPatrons.mockRejectedValueOnce(new Error('Nothing goes to State ILL now'));
    renderAt();
    const orgs = await section('Organizations');
    const button = await within(orgs).findByRole('button', { name: 'Download the patrons who agree to State ILL (CSV)' });
    expect(within(orgs).queryByRole('button', { name: /who agree to Old consortium/ })).not.toBeInTheDocument();
    fireEvent.click(button);
    await waitFor(() => expect(lib.exportLibraryPatrons).toHaveBeenCalledWith('org-1', { for_recipient: 'r1' }));
    expect(await within(orgs).findByText(/Downloaded the patrons who agree to State ILL/)).toBeInTheDocument();
    fireEvent.click(button);
    expect(await within(orgs).findByRole('alert')).toHaveTextContent('Nothing goes to State ILL now');
  });

  it('filters the log, one patron at a time, and pages through it', async () => {
    lib.getLibraryDisclosures.mockResolvedValue({ items: [entry('d1')], total: 250 });
    renderAt('/organizations/org-1/library/sharing?patron=p1');
    const log = await section('What went where');
    expect(within(log).getByText(/One patron's only/)).toBeInTheDocument();
    await waitFor(() => expect(lib.getLibraryDisclosures).toHaveBeenCalledWith('org-1', expect.objectContaining({ patron_id: 'p1', offset: 0 })));
    fireEvent.change(within(log).getByLabelText('To'), { target: { value: 'own' } });
    await waitFor(() => expect(lib.getLibraryDisclosures).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ own_use: true, recipient_id: undefined })));
    fireEvent.change(within(log).getByLabelText('To'), { target: { value: 'r1' } });
    fireEvent.change(within(log).getByLabelText('How'), { target: { value: 'sip2' } });
    fireEvent.change(within(log).getByLabelText('From'), { target: { value: '2026-12-01' } });
    fireEvent.change(within(log).getByLabelText('To the end of'), { target: { value: '2026-12-31' } });
    await waitFor(() => expect(lib.getLibraryDisclosures).toHaveBeenLastCalledWith('org-1', expect.objectContaining({
      recipient_id: 'r1', own_use: undefined, channel: 'sip2', start: '2026-12-01', end: '2026-12-31',
    })));
    expect(await within(log).findByText('1–100 of 250')).toBeInTheDocument();
    fireEvent.click(within(log).getByRole('button', { name: 'Older' }));
    await waitFor(() => expect(lib.getLibraryDisclosures).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ offset: 100 })));
  });

  it('nothing yet, and what each permission shows', async () => {
    lib.getLibraryRecipients.mockResolvedValue({ items: [] });
    lib.getLibraryDisclosures.mockResolvedValue({ items: [], total: 0 });
    grant(['library.patrons.view']);
    const { unmount } = renderAt();
    expect(await screen.findByText('None: patron data goes to no other organization.')).toBeInTheDocument();
    expect(await screen.findByText('Nothing has gone anywhere.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add an organization' })).not.toBeInTheDocument();
    unmount();
    grant(['library.view']);
    renderAt();
    expect(screen.getByText('Seeing this takes the permission to see patrons.')).toBeInTheDocument();
  });
});
