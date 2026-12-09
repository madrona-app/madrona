import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryNoticesPage from '../../pages/library/LibraryNoticesPage';
import LibrarySettingsPage from '../../pages/library/LibrarySettingsPage';
import PatronNotices from '../../components/library/PatronNotices';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import { noticeAbout, noticeName, sendSummary } from '../../components/library/noticeText';
import type { LibraryNotice, LibraryNoticeList, LibrarySettings } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibraryNotices: vi.fn(),
    getLibraryNoticeLetters: vi.fn(),
    printLibraryNoticeLetters: vi.fn(),
    sendLibraryNotices: vi.fn(),
    getLibraryPatron: vi.fn(),
    getLibrarySettings: vi.fn(),
    getLibraryConnections: vi.fn(),
    getLibraryCovers: vi.fn(),
    startLibraryCoverRun: vi.fn(),
    updateLibrarySettings: vi.fn(),
    getLibraryNoticeTexts: vi.fn(),
    saveLibraryNoticeText: vi.fn(),
    previewLibraryNoticeText: vi.fn(),
  };
});

const lib = vi.mocked(libraryApi);
const COVERS: libraryApi.LibraryCovers = { enabled: true, source: 'Open Library', per_run: 300, with_isbn: 120, with_cover: 80, to_check: 30 };
const CONNECTIONS: libraryApi.LibraryConnections = {
  catalog_public: true, catalog_url: 'https://lib.example.org/c/town/library',
  oai_pmh_url: 'https://lib.example.org/api/discover/town/library/oai',
  sru_url: 'https://lib.example.org/api/discover/town/library/sru',
  z3950: { address: null, port: 210, database: 'town' },
};
const perms = vi.mocked(usePermissionsHook.usePermissions);

function grant(keys: string[] | 'all') {
  perms.mockReturnValue({
    hasPermission: vi.fn((k: string) => keys === 'all' || keys.includes(k)),
    hasAnyPermission: vi.fn().mockReturnValue(true),
    hasAllPermissions: vi.fn().mockReturnValue(true),
  } as never);
}

const ADA = { patron_id: 'p1', display_name: 'Okafor, Ada', card_number: 'P-1', expires_on: null, status: 'current' as const, blocked: false };
const BEN = { ...ADA, patron_id: 'p2', display_name: 'Lund, Ben', card_number: 'P-2' };

const notice = (id: string, extra: Partial<LibraryNotice> = {}): LibraryNotice => ({
  notice_id: id, patron: ADA, kind: 'overdue', kind_label: 'Overdue', stage: 1, title: 'Field guide', item_label: 'copy 1',
  about_on: '2026-11-30', status: 'sent', status_label: 'Sent', attempts: 1, last_error: null,
  created_at: '2026-12-01T15:00:00Z', sent_at: '2026-12-01T15:00:05Z', loan_id: 'l1', hold_id: null, ...extra,
});

const LIST: LibraryNoticeList = {
  items: [
    notice('n1', { stage: 2 }),
    notice('n2', { kind: 'hold_ready', kind_label: 'Ready to collect', stage: 0, title: 'Atlas', item_label: null, about_on: '2026-12-08', loan_id: null, hold_id: 'h1' }),
    notice('n3', { patron: BEN, kind: 'due_soon', kind_label: 'Due soon', stage: 0, status: 'no_address', status_label: 'No email address', sent_at: null, attempts: 0 }),
    notice('n4', { status: 'failed', status_label: 'Not sent', sent_at: null, attempts: 2, last_error: 'The email service did not send it.' }),
    notice('n5', { patron: BEN, kind: 'overdue', kind_label: 'Overdue', status: 'no_address', status_label: 'No email address', sent_at: null, attempts: 0, printed_at: '2026-12-02T15:00:00Z' }),
  ],
  total: 5, limit: 25, offset: 0, email_enabled: true, notices_on: true,
};

const SETTINGS: LibrarySettings = {
  marc_org_code: null, catalog_accounts_enabled: false, catalog_pins_enabled: false, catalog_renewals_enabled: false, catalog_holds_enabled: false,
  catalog_requests_enabled: false, catalog_requests_note: null, hold_pickup_days: 7,
  notices_hold_ready: false, notices_due_soon_days: null, notices_overdue_days: [], notices_lost: false, notices_footer: null,
  currency: 'USD', fines_limit: null,
};

const words = (subject: string, opening: string, closing = '') => ({ subject, opening, closing });
const text = (kind: libraryApi.LibraryNoticeKind, stage: number, label: string, standard: libraryApi.LibraryNoticeWords,
  own: Partial<libraryApi.LibraryNoticeWords> | null = null): libraryApi.LibraryNoticeText => ({
  kind, stage, label, standard, ...standard, ...(own ?? {}), own: own !== null,
});
const OVERDUE = words('Overdue at {library}', 'These were due back at the library and are overdue.');
const TEXTS: libraryApi.LibraryNoticeText[] = [
  text('hold_ready', 0, 'Ready to collect', words('Ready for you at {library}', 'These are ready for you to collect:')),
  text('due_soon', 0, 'Due soon', words('Due back soon at {library}', 'These are due back soon:')),
  text('overdue', 1, 'Overdue: first notice', OVERDUE, { subject: 'A reminder from {library}' }),
  text('overdue', 2, 'Overdue: second notice', OVERDUE),
  text('overdue', 3, 'Overdue: third notice', OVERDUE),
  text('lost', 0, 'Counted as lost', words('Counted as lost at {library}', 'These are now counted as lost.')),
];

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/notices" element={<LibraryNoticesPage />} />
          <Route path="/organizations/:orgId/library/settings" element={<LibrarySettingsPage />} />
          <Route path="/patron" element={<PatronNotices orgId="org-1" patronId="p2" hasEmail={false} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryNotices.mockResolvedValue(LIST);
  lib.getLibrarySettings.mockResolvedValue(SETTINGS);
  lib.getLibraryNoticeLetters.mockResolvedValue({ waiting: [], printed: [] });
  lib.getLibraryConnections.mockResolvedValue(CONNECTIONS);
  lib.getLibraryCovers.mockResolvedValue(COVERS);
  lib.getLibraryNoticeTexts.mockResolvedValue({ items: TEXTS, placeholders: { library: "The library's name", name: "The patron's name" } });
});

describe('LibraryNoticesPage', () => {
  it('lists each notice: what, for whom, about what, and whether it went', async () => {
    const { container } = renderAt('/organizations/org-1/library/notices');
    const table = await screen.findByRole('table');
    const rows = within(table).getAllByRole('row').slice(1);
    expect(within(rows[0]).getByRole('rowheader')).toHaveTextContent('Overdue (second notice)');
    expect(within(rows[0]).getByRole('link', { name: 'Okafor, Ada' })).toHaveAttribute('href', '/organizations/org-1/library/patrons/p1');
    expect(rows[0]).toHaveTextContent('Field guide, copy 1: was due Nov 30, 2026');
    expect(rows[1]).toHaveTextContent(/Ready to collect.*Atlas: collect by Dec 8, 2026/);
    expect(rows[2]).toHaveTextContent(/Due soon.*Lund, Ben.*No email address.*Tell them by telephone, or print a letter\./);
    expect(rows[3]).toHaveTextContent('Not sent');
    expect(rows[3]).toHaveTextContent('The email service did not send it. Tried 2 times.');
    expect(rows[4]).toHaveTextContent(/Overdue.*Lund, Ben.*No email address.*Letter printed/);
    expect(screen.queryByText(/Email is turned off/)).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('says when a notice is about a loan that no longer names its patron', async () => {
    lib.getLibraryNotices.mockResolvedValue({ ...LIST, items: [notice('n8', { patron: null, anonymized: true }), notice('n9', { patron: null })], total: 2 });
    renderAt('/organizations/org-1/library/notices');
    const rows = within(await screen.findByRole('table')).getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent('Patron not kept');
    expect(rows[1]).toHaveTextContent('A deleted patron');
  });

  it('shows the notices asked for', async () => {
    renderAt('/organizations/org-1/library/notices?patron=p2');
    await screen.findByRole('table');
    expect(lib.getLibraryNotices).toHaveBeenLastCalledWith('org-1', { patron_id: 'p2', status: 'all', kind: 'all', limit: 25, offset: 0 });
    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'no_address' } });
    await waitFor(() => expect(lib.getLibraryNotices).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ status: 'no_address' })));
    fireEvent.change(screen.getByLabelText('Notice'), { target: { value: 'overdue' } });
    await waitFor(() => expect(lib.getLibraryNotices).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ kind: 'overdue', status: 'no_address' })));
    expect(screen.getByRole('link', { name: 'All notices' })).toBeInTheDocument();
  });

  it('sends now and says what went', async () => {
    lib.sendLibraryNotices.mockResolvedValue({ sent: 3, failed: 1, no_address: 1, more: false, skipped: null });
    renderAt('/organizations/org-1/library/notices');
    fireEvent.click(await screen.findByRole('button', { name: 'Send now' }));
    await waitFor(() => expect(lib.sendLibraryNotices).toHaveBeenCalledWith('org-1'));
    expect(await screen.findByRole('status')).toHaveTextContent(
      '3 notices sent; 1 notice not sent, to try again later; 1 patron notice with no email address, to tell another way.',
    );
  });

  it('says why nothing goes: email off, or no notice on', async () => {
    lib.getLibraryNotices.mockResolvedValueOnce({ ...LIST, email_enabled: false });
    const { unmount } = renderAt('/organizations/org-1/library/notices');
    expect(await screen.findByText(/Email is turned off on this server/)).toBeInTheDocument();
    unmount();
    lib.getLibraryNotices.mockResolvedValue({ ...LIST, items: [], total: 0, notices_on: false });
    renderAt('/organizations/org-1/library/notices');
    expect(await screen.findByText(/No notices are turned on/)).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: 'library settings' })[0]).toHaveAttribute('href', '/organizations/org-1/library/settings#notices');
    expect(screen.getByRole('heading', { name: 'No notices' })).toBeInTheDocument();
  });

  it('offers sending only to those who manage circulation', async () => {
    grant(['library.circulation.view']);
    renderAt('/organizations/org-1/library/notices');
    await screen.findByRole('table');
    expect(screen.queryByRole('button', { name: 'Send now' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Okafor, Ada' })).not.toBeInTheDocument();
  });
});

describe('notice settings', () => {
  const section = () => screen.getByRole('region', { name: 'Notices to patrons' });

  it('turns notices on, with the days and the closing words', async () => {
    lib.updateLibrarySettings.mockResolvedValue({
      ...SETTINGS, notices_hold_ready: true, notices_due_soon_days: 3, notices_overdue_days: [1, 7], notices_lost: true,
      notices_footer: 'Open 10 to 5.',
    });
    renderAt('/organizations/org-1/library/settings');
    const region = await screen.findByRole('region', { name: 'Notices to patrons' });
    fireEvent.click(await within(region).findByRole('checkbox', { name: 'When a copy is ready to collect' }));
    fireEvent.change(within(region).getByLabelText('Days before a loan is due (optional)'), { target: { value: '3' } });
    const overdue = within(region).getByRole('group', { name: 'Overdue notices: days after the due day (optional)' });
    fireEvent.change(within(overdue).getByLabelText('First'), { target: { value: '7' } });
    fireEvent.change(within(overdue).getByLabelText('Second'), { target: { value: '1' } });
    const lost = within(region).getByRole('checkbox', { name: 'When a loan is declared lost' });
    expect(lost).toHaveAccessibleDescription(/with what the patron was charged/);
    fireEvent.click(lost);
    fireEvent.change(within(region).getByLabelText('What every notice ends with (optional)'), { target: { value: ' Open 10 to 5. ' } });
    expect((await checkA11y(region)).violations).toEqual([]);
    fireEvent.click(within(region).getByRole('button', { name: 'Save notice settings' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', {
      notices_hold_ready: true, notices_due_soon_days: 3, notices_overdue_days: [7, 1], notices_lost: true,
      notices_footer: 'Open 10 to 5.',
    }));
    expect(await within(section()).findByText(
      'Saved. Patrons are emailed when a copy is ready to collect; 3 days before a loan is due; 1, 7 days after a loan '
      + 'was due; when a loan is declared lost.',
    )).toBeInTheDocument();
    // As the server keeps them: in order.
    expect(within(overdue).getByLabelText('First')).toHaveValue(1);
    expect(within(overdue).getByLabelText('Second')).toHaveValue(7);
  });

  it('marks days that cannot be, and sends nothing', async () => {
    renderAt('/organizations/org-1/library/settings');
    const region = await screen.findByRole('region', { name: 'Notices to patrons' });
    const soon = await within(region).findByLabelText('Days before a loan is due (optional)');
    fireEvent.change(soon, { target: { value: '20' } });
    fireEvent.click(within(region).getByRole('button', { name: 'Save notice settings' }));
    expect(soon).toHaveFocus();
    expect(soon).toHaveAttribute('aria-invalid', 'true');
    expect(soon).toHaveAccessibleDescription(/from 1 to 14, or leave it empty/);
    fireEvent.change(soon, { target: { value: '' } });
    const overdue = within(region).getByRole('group', { name: 'Overdue notices: days after the due day (optional)' });
    fireEvent.change(within(overdue).getByLabelText('First'), { target: { value: '7' } });
    fireEvent.change(within(overdue).getByLabelText('Third'), { target: { value: '7' } });
    fireEvent.click(within(region).getByRole('button', { name: 'Save notice settings' }));
    expect(within(region).getByText('Choose a different day for each overdue notice.')).toBeInTheDocument();
    expect(within(overdue).getByLabelText('First')).toHaveFocus();
    expect(lib.updateLibrarySettings).not.toHaveBeenCalled();
  });

  it('turns them off', async () => {
    lib.getLibrarySettings.mockResolvedValue({ ...SETTINGS, notices_due_soon_days: 2, notices_overdue_days: [5], notices_lost: true });
    lib.updateLibrarySettings.mockResolvedValue(SETTINGS);
    renderAt('/organizations/org-1/library/settings');
    const region = await screen.findByRole('region', { name: 'Notices to patrons' });
    const soon = await within(region).findByLabelText('Days before a loan is due (optional)');
    await waitFor(() => expect(soon).toHaveValue(2));
    fireEvent.change(soon, { target: { value: '' } });
    fireEvent.change(within(region).getByLabelText('First'), { target: { value: '' } });
    const lost = within(region).getByRole('checkbox', { name: 'When a loan is declared lost' });
    expect(lost).toBeChecked();
    fireEvent.click(lost);
    fireEvent.click(within(region).getByRole('button', { name: 'Save notice settings' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', {
      notices_hold_ready: false, notices_due_soon_days: null, notices_overdue_days: [], notices_lost: false, notices_footer: null,
    }));
    expect(await within(section()).findByText('Saved. No notices are sent.')).toBeInTheDocument();
  });

  it('is read-only without permission to manage settings', async () => {
    grant(['library.view']);
    lib.getLibrarySettings.mockResolvedValue({ ...SETTINGS, notices_hold_ready: true, notices_due_soon_days: 2 });
    renderAt('/organizations/org-1/library/settings');
    const region = await screen.findByRole('region', { name: 'Notices to patrons' });
    const boxes = await within(region).findAllByRole('checkbox');
    expect(boxes).toHaveLength(2);
    boxes.forEach((box) => expect(box).toBeDisabled());
    expect(within(region).getByLabelText('Days before a loan is due (optional)')).toHaveAttribute('readonly');
    expect(within(region).queryByRole('button')).not.toBeInTheDocument();
  });
});

describe('notice words', () => {
  const editor = async () => {
    renderAt('/organizations/org-1/library/settings');
    const region = await screen.findByRole('region', { name: 'Notices to patrons' });
    await within(region).findByLabelText('Notice');
    return region;
  };

  it('shows each notice, marking those in the library\'s words, and saves new words', async () => {
    lib.saveLibraryNoticeText.mockImplementation(async (_org, kind, stage, body) => ({
      ...TEXTS.find((t) => t.kind === kind && t.stage === stage)!, ...body, own: true,
    }) as libraryApi.LibraryNoticeText);
    const { container } = renderAt('/organizations/org-1/library/settings');
    const region = await screen.findByRole('region', { name: 'Notices to patrons' });
    const which = await within(region).findByLabelText('Notice');
    expect(within(which).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Ready to collect', 'Due soon', 'Overdue: first notice (your words)', 'Overdue: second notice',
      'Overdue: third notice', 'Counted as lost',
    ]);
    const form = within(region).getByRole('form', { name: 'Words of the ready to collect notice' });
    expect(within(form).getByLabelText('Subject')).toHaveValue('Ready for you at {library}');
    fireEvent.change(within(form).getByLabelText('Opening'), { target: { value: 'Good news, {name}:' } });
    fireEvent.change(within(form).getByLabelText('Closing'), { target: { value: 'See you soon.' } });
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(form).getByRole('button', { name: 'Save words' }));
    await waitFor(() => expect(lib.saveLibraryNoticeText).toHaveBeenCalledWith('org-1', 'hold_ready', 0, {
      subject: 'Ready for you at {library}', opening: 'Good news, {name}:', closing: 'See you soon.',
    }));
    expect(await within(form).findByText("Saved. Ready to collect notices are in the library's words.")).toBeInTheDocument();
  });

  it('puts a notice back in the standard words', async () => {
    lib.saveLibraryNoticeText.mockResolvedValue({ ...TEXTS[2], subject: OVERDUE.subject, own: false });
    const region = await editor();
    fireEvent.change(within(region).getByLabelText('Notice'), { target: { value: 'overdue:1' } });
    const form = within(region).getByRole('form', { name: 'Words of the overdue: first notice notice' });
    expect(within(form).getByLabelText('Subject')).toHaveValue('A reminder from {library}');
    fireEvent.click(within(form).getByRole('button', { name: 'Use the standard words' }));
    await waitFor(() => expect(lib.saveLibraryNoticeText).toHaveBeenCalledWith('org-1', 'overdue', 1, {
      subject: null, opening: null, closing: null,
    }));
    await waitFor(() => expect(within(form).getByLabelText('Subject')).toHaveValue('Overdue at {library}'));
    expect(within(form).getByText('Saved. Overdue: first notice notices are in the standard words.')).toBeInTheDocument();
  });

  it('previews the notice, and says why words are refused', async () => {
    lib.previewLibraryNoticeText.mockResolvedValueOnce({
      subject: 'Ready for you at Hillside', text: 'Dear Jane Smith,\n\nGood news:\n- Field guide (collect by Friday)', html: '<p>x</p>',
    });
    const region = await editor();
    const form = within(region).getByRole('form', { name: 'Words of the ready to collect notice' });
    fireEvent.change(within(form).getByLabelText('Opening'), { target: { value: 'Good news:' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Preview' }));
    const preview = await within(form).findByRole('region', { name: 'Preview, to a made-up patron about made-up copies' });
    expect(preview).toHaveTextContent('Subject: Ready for you at Hillside');
    expect(preview).toHaveTextContent('Dear Jane Smith,');
    expect(lib.previewLibraryNoticeText).toHaveBeenCalledWith('org-1', 'hold_ready', 0, {
      subject: 'Ready for you at {library}', opening: 'Good news:', closing: '',
    });
    lib.saveLibraryNoticeText.mockRejectedValue(new Error("The opening has {nmae}, which isn't filled in."));
    fireEvent.change(within(form).getByLabelText('Opening'), { target: { value: 'Dear {nmae}' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save words' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent("The opening has {nmae}, which isn't filled in.");
    fireEvent.change(within(form).getByLabelText('Subject'), { target: { value: ' ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save words' }));
    expect(within(form).getByRole('alert')).toHaveTextContent('Give the subject, or use the standard words.');
  });

  it('shows the words, without changing them, to someone who may only look', async () => {
    grant(['library.view']);
    const region = await editor();
    const form = within(region).getByRole('form', { name: 'Words of the ready to collect notice' });
    expect(within(form).getByLabelText('Subject')).toHaveAttribute('readonly');
    expect(within(form).queryByRole('button', { name: 'Save words' })).not.toBeInTheDocument();
    expect(within(form).queryByRole('button', { name: 'Preview' })).not.toBeInTheDocument();
  });
});

describe('PatronNotices', () => {
  it('lists a patron’s notices, and says when they have no email address', async () => {
    lib.getLibraryNotices.mockResolvedValue({ ...LIST, items: [LIST.items[2]], total: 12 });
    renderAt('/patron');
    expect(await screen.findByText(/No email address: their notices are listed for the desk/)).toBeInTheDocument();
    const [item] = await screen.findAllByRole('listitem');
    expect(item).toHaveTextContent(/Due soon.*Field guide, copy 1: due Nov 30, 2026.*No email address · Dec 1, 2026/);
    expect(lib.getLibraryNotices).toHaveBeenCalledWith('org-1', { patron_id: 'p2', limit: 10 });
    expect(screen.getByRole('link', { name: 'All their notices' })).toHaveAttribute('href', '/organizations/org-1/library/notices?patron=p2');
  });
});

describe('noticeText', () => {
  it('names notices and what they were about', () => {
    expect(noticeName({ kind: 'overdue', kind_label: 'Overdue', stage: 3 })).toBe('Overdue (third notice)');
    expect(noticeName({ kind: 'due_soon', kind_label: 'Due soon', stage: 0 })).toBe('Due soon');
    expect(noticeAbout({ kind: 'due_soon', title: null, item_label: 'v.2', about_on: '2026-12-10' }))
      .toBe('A title no longer in the catalog, v.2: due Dec 10, 2026');
    expect(noticeName({ kind: 'lost', kind_label: 'Lost', stage: 0 })).toBe('Lost');
    expect(noticeAbout({ kind: 'lost', title: 'Field guide', item_label: 'copy 1', about_on: '2026-11-02' }))
      .toBe('Field guide, copy 1: was due Nov 2, 2026');
  });

  it('says what sending did, or why it did nothing', () => {
    const none = { sent: 0, failed: 0, no_address: 0, more: false, skipped: null };
    expect(sendSummary(none)).toBe('Nothing to send: no notice is due now.');
    expect(sendSummary({ ...none, skipped: 'email_off' })).toBe('Nothing was sent: email is turned off on this server.');
    expect(sendSummary({ ...none, skipped: 'off' })).toMatch(/no notices are turned on/);
    expect(sendSummary({ ...none, skipped: 'busy' })).toMatch(/being sent already/);
    expect(sendSummary({ ...none, sent: 1, more: true })).toBe('1 notice sent. More are waiting, and go on the next run.');
  });
});
