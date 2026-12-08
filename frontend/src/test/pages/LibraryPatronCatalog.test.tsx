import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { HelmetProvider } from 'react-helmet-async';
import LibraryRecordPublicPage from '../../pages/discover/LibraryRecordPublicPage';
import LibraryPatronSignInPage from '../../pages/discover/libraryPatron/LibraryPatronSignInPage';
import LibraryPatronWelcomePage from '../../pages/discover/libraryPatron/LibraryPatronWelcomePage';
import LibraryPatronRequestsPage from '../../pages/discover/libraryPatron/LibraryPatronRequestsPage';
import LibraryPatronAccountPage from '../../pages/discover/libraryPatron/LibraryPatronAccountPage';
import { rememberReturn, takeReturn } from '../../pages/discover/libraryPatron/patronText';
import * as discoverApi from '../../lib/api/discover';
import * as contentApi from '../../lib/api/content';
import * as catalogApi from '../../lib/api/discoverLibrary';
import * as patronApi from '../../lib/api/discoverLibraryPatron';
import { ApiError } from '../../lib/apiClient';
import { checkA11y } from '../a11y';
import type { PublicLibraryRecord } from '../../lib/api/discoverLibrary';
import type {
  LibraryClosedDays, LibraryPatronFeatures, LibraryPatronIdentity, MyLibraryHold, MyLibraryLoan, MyLibraryRequest,
} from '../../lib/api/discoverLibraryPatron';

vi.mock('../../lib/api/discover', () => ({ getDiscoverInfo: vi.fn() }));
vi.mock('../../lib/api/content', () => ({ getPublicMenu: vi.fn() }));
vi.mock('../../lib/api/discoverLibrary', () => ({ getPublicLibraryRecord: vi.fn() }));
vi.mock('../../lib/api/discoverLibraryPatron', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/discoverLibraryPatron')>();
  return {
    ...actual,
    getLibraryPatronSession: vi.fn(),
    requestLibraryPatronSignInLink: vi.fn(),
    exchangeLibraryPatronSignInLink: vi.fn(),
    libraryPatronSignOut: vi.fn(),
    getMyLibraryRequests: vi.fn(),
    placeMyLibraryRequest: vi.fn(),
    cancelMyLibraryRequest: vi.fn(),
    getMyLibraryLoans: vi.fn(),
    renewMyLibraryLoan: vi.fn(),
    getMyLibraryHolds: vi.fn(),
    placeMyLibraryHold: vi.fn(),
    cancelMyLibraryHold: vi.fn(),
    getMyLibraryCharges: vi.fn(),
    signInWithLibraryPatronPin: vi.fn(),
    chooseMyLibraryPatronPin: vi.fn(),
    unlinkMySignInService: vi.fn(),
  };
});

const catalog = vi.mocked(catalogApi);
const patrons = vi.mocked(patronApi);

const ADA: LibraryPatronIdentity = {
  display_name: 'Ada Okafor', card_number: 'R-1', registration_current: true, registration_ends: null,
  blocked: false, blocked_until: null, block_message: null, has_pin: false,
};
const NOTE = 'Requests before noon are ready the same day.';

const SHELVED = { location: 'Reading Room', temporary_location: null, call_number: 'QA1', material_type: null };
const RECORD: PublicLibraryRecord = {
  bib_record_id: 'r1', title: 'Letters home', subtitle: null, statement_of_responsibility: null,
  record_type: 'book', edition: null, place: null, publisher: null, date_display: null, extent: null,
  series_statement: null, language: null, isbn: null, issn: null, lccn: null, oclc_number: null, call_number: 'QA1',
  format_notes: null, notes: null, names: [], subjects: [], copy_notes: [], images: [], requests_enabled: true,
  holdings: [{
    location: 'Reading Room', call_number: 'QA1', holdings_statement: null, public_note: null,
    items: [
      { copy_number: null, enumeration: 'v.1', chronology: null, ...SHELVED, status: 'available', status_label: 'Available',
        restrictions: [], images: [], item_id: 'i1', requestable: true },
      { copy_number: null, enumeration: 'v.2', chronology: null, ...SHELVED, status: 'in_use', status_label: 'In use',
        restrictions: [], images: [], item_id: 'i2', requestable: false },
    ],
  }],
};

const request = (id: string, status: MyLibraryRequest['status'], extra: Partial<MyLibraryRequest> = {}): MyLibraryRequest => ({
  request_id: id, status,
  status_label: { pending: 'Requested', on_hold: 'Ready at the desk', in_use: 'In use', completed: 'Returned', cancelled: 'Cancelled' }[status],
  title: 'Letters home', bib_record_id: 'r1', copy: 'v.1', needed_on: null, notes: null,
  requested_at: '2026-12-01T10:00:00Z', closed_at: null, can_cancel: status === 'pending', ...extra,
});

const loan = (id: string, extra: Partial<MyLibraryLoan> = {}): MyLibraryLoan => ({
  loan_id: id, title: 'Letters home', bib_record_id: 'r1', copy: 'v.1', loaned_at: '2026-11-20T15:00:00Z',
  due_at: '2026-12-11T04:59:00Z', due_on: '2026-12-10', due_time: null, overdue: false, lost_on: null, renewals: 0,
  can_renew: true, renew_problem: null, ...extra,
});

const hold = (id: string, status: MyLibraryHold['status'], extra: Partial<MyLibraryHold> = {}): MyLibraryHold => ({
  hold_id: id, status,
  status_label: { waiting: 'Waiting', ready: 'Ready to collect', fulfilled: 'Checked out to you', cancelled: 'Cancelled', expired: 'No longer needed' }[status],
  title: 'Letters home', bib_record_id: 'r1', item_level: false, copy: null, queue_position: status === 'waiting' ? 1 : null,
  suspended: false, suspended_until: null, expires_on: null, placed_at: '2026-11-25T10:00:00Z', pickup_by: null,
  closed_at: status === 'waiting' || status === 'ready' ? null : '2026-11-28T10:00:00Z',
  can_cancel: status === 'waiting' || status === 'ready', ...extra,
});

function Where() {
  const loc = useLocation();
  return <p data-testid="where">{loc.pathname}</p>;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <HelmetProvider>
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/c/:orgSlug/library" element={<Where />} />
            <Route path="/c/:orgSlug/library/patron/sign-in" element={<><LibraryPatronSignInPage /><Where /></>} />
            <Route path="/c/:orgSlug/library/patron/welcome" element={<LibraryPatronWelcomePage />} />
            <Route path="/c/:orgSlug/library/patron/requests" element={<LibraryPatronRequestsPage />} />
            <Route path="/c/:orgSlug/library/patron/account" element={<><LibraryPatronAccountPage /><Where /></>} />
            <Route path="/c/:orgSlug/library/:recordId" element={<><LibraryRecordPublicPage /><Where /></>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </HelmetProvider>,
  );
}

const OPEN_DAILY = { weekdays: [], closures: [] };
const REQUESTS_ONLY: LibraryPatronFeatures = { pins: false, renewals: false, holds: false, requests: true };
const EVERYTHING: LibraryPatronFeatures = { pins: false, renewals: true, holds: true, requests: true };
const WITH_PINS: LibraryPatronFeatures = { ...REQUESTS_ONLY, pins: true };
const OFF = { enabled: false, features: patronApi.NO_FEATURES, note: null, closed: OPEN_DAILY, patron: null };
const signedIn = (
  patron: LibraryPatronIdentity | null = ADA, closed: LibraryClosedDays = OPEN_DAILY, features = REQUESTS_ONLY,
) => patrons.getLibraryPatronSession.mockResolvedValue({ enabled: true, features, note: NOTE, closed, patron });

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(discoverApi.getDiscoverInfo).mockResolvedValue({ organization_name: 'Reading Library', library_catalog: true } as never);
  vi.mocked(contentApi.getPublicMenu).mockResolvedValue({ items: [] } as never);
  catalog.getPublicLibraryRecord.mockResolvedValue(RECORD);
  signedIn(null);
  patrons.getMyLibraryLoans.mockResolvedValue({ patron: ADA, cannot_renew: null, loans: [] });
  patrons.getMyLibraryHolds.mockResolvedValue({ patron: ADA, cannot_hold: null, pickup_days: 7, open: [], closed: [] });
  patrons.getMyLibraryRequests.mockResolvedValue({ patron: ADA, open: [], closed: [] });
  patrons.getMyLibraryCharges.mockResolvedValue({ currency: 'USD', balance: '0.00', limit: null, refund_due: '0.00', charges: [] });
});
afterEach(() => window.localStorage.clear());

describe('requesting from a record', () => {
  it('offers signing in on copies on the shelf, and remembers the record', async () => {
    const { container } = renderAt('/c/lib/library/r1');
    const table = await screen.findByRole('table');
    const v1 = within(table).getByRole('rowheader', { name: 'v.1' }).closest('tr')!;
    const link = await within(v1).findByRole('link', { name: 'Sign in to request v.1' });
    expect(link).toHaveAttribute('href', '/c/lib/library/patron/sign-in');
    expect(within(within(table).getByRole('rowheader', { name: 'v.2' }).closest('tr')!).queryByRole('link')).not.toBeInTheDocument();
    expect(screen.getByText(/Registered readers can request copies/)).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(link);
    expect(takeReturn('lib')).toBe('/c/lib/library/r1');
  });

  it('lets a signed-in patron request a copy', async () => {
    signedIn();
    patrons.placeMyLibraryRequest.mockRejectedValueOnce(new Error('Someone else has asked for this copy.'));
    patrons.placeMyLibraryRequest.mockResolvedValueOnce(request('q1', 'pending'));
    renderAt('/c/lib/library/r1');
    expect(await screen.findByText(/Signed in as Ada Okafor/)).toBeInTheDocument();
    expect(screen.getByText(NOTE)).toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: 'Request v.1' }));
    const form = screen.getByRole('form', { name: 'Request v.1' });
    fireEvent.change(within(form).getByLabelText('The day you will come (optional)'), { target: { value: '2000-01-01' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Send request' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Choose today or a later day.');
    fireEvent.change(within(form).getByLabelText('The day you will come (optional)'), { target: { value: '' } });
    fireEvent.change(within(form).getByLabelText('A note for the desk (optional)'), { target: { value: ' Box 3 ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Send request' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Someone else has asked');
    fireEvent.click(within(form).getByRole('button', { name: 'Send request' }));
    await waitFor(() => expect(patrons.placeMyLibraryRequest).toHaveBeenLastCalledWith('lib', { item_id: 'i1', needed_on: null, notes: 'Box 3' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Requested.');
    expect(screen.getByRole('link', { name: 'See my requests' })).toHaveAttribute('href', '/c/lib/library/patron/account');
  });

  it('says when the library is closed, and refuses those days before sending', async () => {
    signedIn(ADA, { weekdays: [7], closures: [{ name: 'Winter break', starts_on: '2099-12-24', ends_on: '2100-01-02' }] });
    patrons.placeMyLibraryRequest.mockResolvedValue({} as never);
    renderAt('/c/lib/library/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'Request v.1' }));
    const form = screen.getByRole('form', { name: 'Request v.1' });
    const day = within(form).getByLabelText('The day you will come (optional)');
    expect(day).toHaveAccessibleDescription(/^The library is closed on Sundays and from .+ to .+ \(Winter break\)\.$/);
    const send = () => fireEvent.click(within(form).getByRole('button', { name: 'Send request' }));
    fireEvent.change(day, { target: { value: '2099-12-25' } });
    send();
    expect(await within(form).findByRole('alert')).toHaveTextContent(/closed on .+ \(Winter break\)\. Choose another day\./);
    fireEvent.change(day, { target: { value: '2099-12-20' } });
    send();
    expect(await within(form).findByRole('alert')).toHaveTextContent('The library is closed on Sundays. Choose another day.');
    expect(patrons.placeMyLibraryRequest).not.toHaveBeenCalled();
    fireEvent.change(day, { target: { value: '2099-12-21' } });
    send();
    await waitFor(() => expect(patrons.placeMyLibraryRequest).toHaveBeenCalledWith('lib', { item_id: 'i1', needed_on: '2099-12-21', notes: null }));
  });

  it('tells a blocked patron why, and offers nothing to request', async () => {
    signedIn({ ...ADA, blocked: true, block_message: 'Please see the librarian' });
    renderAt('/c/lib/library/r1');
    expect(await screen.findByText("You can't request items. Please see the librarian")).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Request/ })).not.toBeInTheDocument();
  });

  it('offers nothing where the library takes no requests', async () => {
    patrons.getLibraryPatronSession.mockResolvedValue(OFF);
    renderAt('/c/lib/library/r1');
    await screen.findByRole('table');
    expect(screen.queryByText(/Sign in to request/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Registered readers/)).not.toBeInTheDocument();
  });
});

describe('LibraryPatronSignInPage', () => {
  it('sends a link, saying the same whoever asks', async () => {
    patrons.requestLibraryPatronSignInLink.mockResolvedValue('If that address is on a library patron’s record, a sign-in link is on its way.');
    const { container } = renderAt('/c/lib/library/patron/sign-in');
    fireEvent.click(await screen.findByRole('button', { name: 'Email me a sign-in link' }));
    expect(await screen.findByText('Enter your email address, for example name@example.org.')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Email address'), { target: { value: ' ada@example.com ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Email me a sign-in link' }));
    await waitFor(() => expect(patrons.requestLibraryPatronSignInLink).toHaveBeenCalledWith('lib', 'ada@example.com'));
    expect(await screen.findByRole('status')).toHaveTextContent('a sign-in link is on its way');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('says to wait when there were too many requests', async () => {
    patrons.requestLibraryPatronSignInLink.mockRejectedValue(new ApiError('Too many', 429));
    renderAt('/c/lib/library/patron/sign-in');
    fireEvent.change(await screen.findByLabelText('Email address'), { target: { value: 'ada@example.com' } });
    fireEvent.click(screen.getByRole('button', { name: 'Email me a sign-in link' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Wait 15 minutes');
  });

  it('says so where the library takes no requests', async () => {
    patrons.getLibraryPatronSession.mockResolvedValue(OFF);
    renderAt('/c/lib/library/patron/sign-in');
    expect(await screen.findByRole('heading', { name: 'Library accounts are not available' })).toBeInTheDocument();
  });
});

describe('LibraryPatronWelcomePage', () => {
  it('spends the link from the address, and offers the way back', async () => {
    patrons.exchangeLibraryPatronSignInLink.mockResolvedValue(ADA);
    rememberReturn('lib', '/c/lib/library/r1');
    window.history.replaceState(null, '', '/c/lib/library/patron/welcome#token=abc123');
    renderAt('/c/lib/library/patron/welcome');
    expect(await screen.findByRole('heading', { name: 'You are signed in' })).toHaveFocus();
    expect(patrons.exchangeLibraryPatronSignInLink).toHaveBeenCalledWith('lib', 'abc123');
    expect(window.location.hash).toBe('');
    expect(screen.getByRole('link', { name: 'Back to the item you were looking at' })).toHaveAttribute('href', '/c/lib/library/r1');
    expect(screen.getByRole('link', { name: 'Go to my account' })).toHaveAttribute('href', '/c/lib/library/patron/account');
  });

  it('takes the first loader away when the emailed link opens the page', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const loader = document.createElement('div');
      loader.id = 'initial-loader';
      document.body.appendChild(loader);
      patrons.exchangeLibraryPatronSignInLink.mockResolvedValue(ADA);
      window.history.replaceState(null, '', '/c/lib/library/patron/welcome#token=abc123');
      renderAt('/c/lib/library/patron/welcome');
      await screen.findByRole('heading', { name: 'You are signed in' });
      expect(loader).toHaveClass('fade-out');
      vi.advanceTimersByTime(300);
      expect(document.getElementById('initial-loader')).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('says when the link is missing or not accepted', async () => {
    patrons.exchangeLibraryPatronSignInLink.mockRejectedValue(new ApiError('bad', 400));
    window.history.replaceState(null, '', '/c/lib/library/patron/welcome#token=used');
    renderAt('/c/lib/library/patron/welcome');
    expect(await screen.findByRole('heading', { name: 'Sign-in link not accepted' })).toBeInTheDocument();
    expect(screen.getByText(/may have been used already or expired/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Request a new sign-in link' })).toHaveAttribute('href', '/c/lib/library/patron/sign-in');
  });

  it('only goes back to a search or a record in this library', () => {
    for (const elsewhere of ['https://elsewhere.example/phish', '/c/lib/libraryish', '/c/other/library/r1', '/c/lib/library']) {
      rememberReturn('lib', elsewhere);
      expect(takeReturn('lib')).toBeNull();
    }
    window.localStorage.setItem('library-patron-return:lib', '/c/lib/library/r1');
    expect(takeReturn('lib')).toBeNull();
  });

  it('goes back only to what was looked at lately, and once', () => {
    rememberReturn('lib', '/c/lib/library?q=trees');
    expect(takeReturn('lib')).toBe('/c/lib/library?q=trees');
    expect(takeReturn('lib')).toBeNull();
    vi.useFakeTimers({ now: Date.now() - 61 * 60 * 1000 });
    rememberReturn('lib', '/c/lib/library?q=trees');
    vi.useRealTimers();
    expect(takeReturn('lib')).toBeNull();
  });

  it('offers the way back to a search', async () => {
    patrons.exchangeLibraryPatronSignInLink.mockResolvedValue(ADA);
    rememberReturn('lib', '/c/lib/library?q=trees');
    window.history.replaceState(null, '', '/c/lib/library/patron/welcome#token=abc123');
    renderAt('/c/lib/library/patron/welcome');
    expect(await screen.findByRole('link', { name: 'Back to your search' })).toHaveAttribute('href', '/c/lib/library?q=trees');
  });
});

describe('opening the account page', () => {
  it('moves no one as it loads, and has the way back to the catalog', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    patrons.getMyLibraryHolds.mockResolvedValue({ patron: ADA, cannot_hold: null, pickup_days: 7, open: [hold('h1', 'waiting')], closed: [] });
    renderAt('/c/lib/library/patron/account');
    expect(await screen.findByRole('heading', { name: 'Holds' })).toBeInTheDocument();
    await screen.findByRole('heading', { name: 'Reading-room requests' });
    expect(document.body).toHaveFocus();
    const crumbs = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(within(crumbs).getByRole('link', { name: 'Library catalog' })).toHaveAttribute('href', '/c/lib/library');
    expect(within(crumbs).getByText('My account')).toBeInTheDocument();
  });
});

describe('requests on the account page', () => {
  it('lists open and earlier requests, cancels one, and signs out', async () => {
    signedIn();
    patrons.getMyLibraryRequests.mockResolvedValue({
      patron: ADA,
      open: [request('q1', 'pending', { needed_on: '2026-12-05', notes: 'Box 3' }), request('q2', 'on_hold', { title: 'Atlas', copy: null })],
      closed: [request('q3', 'completed', { bib_record_id: null, title: 'Hidden now' })],
    });
    patrons.cancelMyLibraryRequest.mockResolvedValue(request('q1', 'cancelled'));
    patrons.libraryPatronSignOut.mockResolvedValue();
    const { container } = renderAt('/c/lib/library/patron/requests');
    // The old address opens the account.
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/c/lib/library/patron/account'));
    const open = await screen.findByRole('region', { name: 'Open' });
    const items = within(open).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent(/Letters home, v\.1.*Requested · requested .* · for /);
    expect(items[0]).toHaveTextContent('Box 3');
    expect(within(items[1]).queryByRole('button')).not.toBeInTheDocument();
    expect(items[1]).toHaveTextContent('Ready at the desk');
    expect(open).toHaveTextContent('tell the reading-room staff');
    const earlier = screen.getByRole('region', { name: 'Earlier' });
    expect(within(earlier).getByText('Hidden now')).not.toHaveAttribute('href');
    expect(screen.getByText(NOTE)).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(within(items[0]).getByRole('button', { name: 'Cancel request: Letters home' }));
    await waitFor(() => expect(patrons.cancelMyLibraryRequest).toHaveBeenCalledWith('lib', 'q1'));
    expect(await screen.findByText('Cancelled: Letters home.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    await waitFor(() => expect(patrons.libraryPatronSignOut).toHaveBeenCalledWith('lib'));
  });

  it('tells a patron whose registration ended', async () => {
    const ended = { ...ADA, registration_current: false, registration_ends: '2026-01-31' };
    signedIn(ended);
    patrons.getMyLibraryRequests.mockResolvedValue({ patron: ended, open: [], closed: [] });
    patrons.getMyLibraryLoans.mockResolvedValue({ patron: ended, cannot_renew: null, loans: [] });
    renderAt('/c/lib/library/patron/account');
    expect(await screen.findByText(/Your registration ended on .*Ask the library to renew it/)).toBeInTheDocument();
    expect(await screen.findByText(/Nothing requested/)).toBeInTheDocument();
  });

  it('asks to sign in when there is no session', async () => {
    patrons.getMyLibraryLoans.mockRejectedValue(new ApiError('Sign in', 401));
    renderAt('/c/lib/library/patron/account');
    expect(await screen.findByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/c/lib/library/patron/sign-in');
  });
});

describe('loans on the account page', () => {
  it('lists what is on loan, renews one, and says why another cannot be', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    patrons.getMyLibraryLoans.mockResolvedValue({
      patron: ADA, cannot_renew: null,
      loans: [
        loan('l1', { overdue: true, due_on: '2026-11-30', title: 'Atlas', copy: null, lost_on: '2099-12-30' }),
        loan('l2', { due_time: '15:00', renewals: 1, lost_on: '2100-01-09' }),
        loan('l3', { title: 'Wanted', can_renew: false, renew_problem: 'Someone else is waiting for this title, so it can’t be renewed.' }),
      ],
    });
    patrons.renewMyLibraryLoan.mockRejectedValueOnce(new Error('You’ve renewed this loan 2 times, as often as the library allows.'));
    patrons.renewMyLibraryLoan.mockResolvedValueOnce(loan('l2', { due_on: '2026-12-31', due_time: null, renewals: 2 }));
    const { container } = renderAt('/c/lib/library/patron/account');
    const onLoan = await screen.findByRole('region', { name: 'On loan' });
    const rows = within(onLoan).getAllByRole('listitem');
    expect(rows[0]).toHaveTextContent(/Atlas.*Overdue: was due Nov 30, 2026/);
    expect(rows[0]).toHaveTextContent(/If it isn.t back before Dec 30, 2099, it will be counted as lost\./);
    expect(rows[1]).toHaveTextContent(/Letters home, v\.1.*Due Dec 10, 2026 at 3:00 PM · renewed 1 time/);
    // Not overdue: nothing said of it yet.
    expect(rows[1]).not.toHaveTextContent('counted as lost');
    expect(rows[2]).toHaveTextContent('Someone else is waiting for this title');
    expect(within(rows[2]).queryByRole('button')).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(within(rows[1]).getByRole('button', { name: 'Renew: Letters home' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Not renewed: Letters home. You’ve renewed this loan 2 times');
    fireEvent.click(within(rows[1]).getByRole('button', { name: 'Renew: Letters home' }));
    await waitFor(() => expect(patrons.renewMyLibraryLoan).toHaveBeenLastCalledWith('lib', 'l2'));
    expect(await screen.findByText('Renewed: Letters home. Now due Dec 31, 2026.')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('sends patrons to the desk where renewing here is off', async () => {
    signedIn();
    patrons.getMyLibraryLoans.mockResolvedValue({ patron: ADA, cannot_renew: null, loans: [loan('l1', { can_renew: false })] });
    renderAt('/c/lib/library/patron/account');
    const onLoan = await screen.findByRole('region', { name: 'On loan' });
    expect(within(onLoan).queryByRole('button')).not.toBeInTheDocument();
    expect(onLoan).toHaveTextContent('To renew a loan, ask at the library.');
    // No holds, and the library takes none here: no section for them.
    expect(screen.queryByRole('region', { name: 'Holds' })).not.toBeInTheDocument();
  });

  it('says why a blocked patron can do none of it', async () => {
    const blocked = { ...ADA, blocked: true, block_message: 'Please see the librarian.' };
    signedIn(blocked, OPEN_DAILY, EVERYTHING);
    patrons.getMyLibraryLoans.mockResolvedValue({ patron: blocked, cannot_renew: 'You can’t renew loans.', loans: [loan('l1', { can_renew: false })] });
    renderAt('/c/lib/library/patron/account');
    expect(await screen.findByText("You can't renew loans, place holds or request items. Please see the librarian.")).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'On loan' })).toHaveTextContent('Renewing is not possible until that is resolved.');
  });
});

describe('holds on the account page', () => {
  it('lists ready and waiting holds, and cancels one only once confirmed', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    patrons.getMyLibraryHolds.mockResolvedValue({
      patron: ADA, cannot_hold: null, pickup_days: 5,
      open: [
        hold('h1', 'ready', { title: 'Atlas', copy: 'copy 2', pickup_by: '2026-12-08' }),
        hold('h2', 'waiting', { queue_position: 2, expires_on: '2027-01-31' }),
        hold('h4', 'waiting', { title: 'Away', status_label: 'Suspended', suspended: true, suspended_until: '2026-12-15' }),
      ],
      closed: [hold('h3', 'expired', { title: 'Old map', status_label: 'Not collected in time' })],
    });
    patrons.cancelMyLibraryHold.mockResolvedValue(hold('h2', 'cancelled'));
    const { container } = renderAt('/c/lib/library/patron/account');
    const holds = await screen.findByRole('region', { name: 'Holds' });
    const [ready, waiting, away] = within(holds).getAllByRole('listitem');
    expect(ready).toHaveTextContent(/Atlas, copy 2.*Ready to collect by Dec 8, 2026/);
    expect(waiting).toHaveTextContent(/Waiting · number 2 in the queue · not needed after Jan 31, 2027/);
    expect(away).toHaveTextContent(/Away.*Suspended until Dec 15, 2026 · number 1 in the queue/);
    expect(holds).toHaveTextContent('It is kept for you for 5 days the library is open.');
    const closed = within(holds).getByRole('region', { name: 'Closed in the last 30 days' });
    expect(closed).toHaveTextContent(/Old map.*Not collected in time/);
    expect(within(closed).queryByRole('button')).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(within(ready).getByRole('button', { name: 'Cancel hold: Atlas' }));
    const askReady = within(ready).getByRole('group', { name: 'Cancel your hold on Atlas?' });
    expect(askReady).toHaveTextContent('The copy put aside for you goes to the next person waiting.');
    fireEvent.click(within(askReady).getByRole('button', { name: 'Keep it' }));
    expect(within(ready).queryByRole('group')).not.toBeInTheDocument();

    fireEvent.click(within(waiting).getByRole('button', { name: 'Cancel hold: Letters home' }));
    const ask = within(waiting).getByRole('group', { name: 'Cancel your hold on Letters home?' });
    expect(ask).toHaveTextContent('You lose your place in the queue.');
    expect(patrons.cancelMyLibraryHold).not.toHaveBeenCalled();
    fireEvent.click(within(ask).getByRole('button', { name: 'Cancel the hold' }));
    await waitFor(() => expect(patrons.cancelMyLibraryHold).toHaveBeenCalledWith('lib', 'h2'));
    expect(await screen.findByText('Hold cancelled: Letters home.')).toBeInTheDocument();
  });

  it('invites holds when there are none', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    renderAt('/c/lib/library/patron/account');
    const holds = await screen.findByRole('region', { name: 'Holds' });
    expect(holds).toHaveTextContent('No holds. Find a title in the library catalog and place a hold.');
  });
});

describe('placing a hold from a record', () => {
  const ONE_COPY: PublicLibraryRecord = {
    ...RECORD, requests_enabled: false, holds_enabled: true,
    holdings: [{ ...RECORD.holdings[0], items: [{ ...RECORD.holdings[0].items[1], enumeration: null, requestable: undefined }] }],
  };

  it('invites signing in where the library takes holds', async () => {
    patrons.getLibraryPatronSession.mockResolvedValue({ ...OFF, enabled: true, features: EVERYTHING });
    catalog.getPublicLibraryRecord.mockResolvedValue(ONE_COPY);
    renderAt('/c/lib/library/r1');
    expect(await screen.findByText(/Registered readers can place holds on this title\./)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/c/lib/library/patron/sign-in');
    expect(screen.queryByRole('button', { name: 'Place a hold' })).not.toBeInTheDocument();
  });

  it('places a hold on the title, saying where the patron is in the queue', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    catalog.getPublicLibraryRecord.mockResolvedValue(ONE_COPY);
    patrons.placeMyLibraryHold.mockRejectedValueOnce(new Error('You have a copy of this title on loan already.'));
    patrons.placeMyLibraryHold.mockResolvedValueOnce(hold('h9', 'waiting', { queue_position: 3 }));
    const { container } = renderAt('/c/lib/library/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'Place a hold' }));
    const form = screen.getByRole('form', { name: 'Place a hold' });
    const lastDay = within(form).getByLabelText('Not needed after (optional)');
    expect(lastDay).toHaveAccessibleDescription('If no copy is ready for you by then, the hold ends.');
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.change(lastDay, { target: { value: '2000-01-01' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Place hold' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Choose today or a later day.');
    expect(patrons.placeMyLibraryHold).not.toHaveBeenCalled();
    fireEvent.change(lastDay, { target: { value: '2099-06-30' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Place hold' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('You have a copy of this title on loan already.');
    fireEvent.click(within(form).getByRole('button', { name: 'Place hold' }));
    await waitFor(() => expect(patrons.placeMyLibraryHold).toHaveBeenLastCalledWith('lib', {
      bib_record_id: 'r1', item_id: null, expires_on: '2099-06-30',
    }));
    expect(await screen.findByRole('status')).toHaveTextContent('Hold placed. You are number 3 in the queue.');
    expect(screen.getByRole('link', { name: 'See my holds' })).toHaveAttribute('href', '/c/lib/library/patron/account');
  });

  it('holds one volume of a set', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    catalog.getPublicLibraryRecord.mockResolvedValue({ ...RECORD, holds_enabled: true });
    patrons.placeMyLibraryHold.mockResolvedValue(hold('h9', 'waiting', { item_level: true, copy: 'v.2', queue_position: 1 }));
    renderAt('/c/lib/library/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'Place a hold' }));
    expect(screen.getByRole('form', { name: 'Place a hold' })).toHaveTextContent('To hold a particular volume, use Hold beside it below.');
    const v2 = within(screen.getByRole('table')).getByRole('rowheader', { name: 'v.2' }).closest('tr')!;
    fireEvent.click(within(v2).getByRole('button', { name: 'Place a hold on v.2' }));
    fireEvent.click(within(within(v2).getByRole('form', { name: 'Place a hold on v.2' })).getByRole('button', { name: 'Place hold' }));
    await waitFor(() => expect(patrons.placeMyLibraryHold).toHaveBeenCalledWith('lib', {
      bib_record_id: 'r1', item_id: 'i2', expires_on: null,
    }));
    expect(await within(v2).findByRole('status')).toHaveTextContent('Hold placed. You are first in the queue.');
  });

  it('tells a blocked patron why, and offers neither holds nor requests', async () => {
    signedIn({ ...ADA, blocked: true, block_message: 'Please see the librarian' }, OPEN_DAILY, EVERYTHING);
    catalog.getPublicLibraryRecord.mockResolvedValue({ ...RECORD, holds_enabled: true });
    renderAt('/c/lib/library/r1');
    expect(await screen.findByText("You can't place holds or request items. Please see the librarian")).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /hold|Request/i })).not.toBeInTheDocument();
  });
});

describe('charges on the account page', () => {
  it('says nothing when nothing is owed', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    renderAt('/c/lib/library/patron/account');
    await screen.findByRole('heading', { name: 'My account' });
    await waitFor(() => expect(patrons.getMyLibraryCharges).toHaveBeenCalledWith('lib'));
    expect(screen.queryByRole('region', { name: 'What you owe' })).not.toBeInTheDocument();
  });

  it('lists what is owed, to pay at the library, and why renewing is stopped', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    patrons.getMyLibraryLoans.mockResolvedValue({
      patron: ADA, cannot_renew: 'You owe the library £5.50. Please pay at the library before you renew loans.', loans: [loan('l1')],
    });
    patrons.getMyLibraryCharges.mockResolvedValue({
      currency: 'GBP', balance: '5.50', limit: '5.00', refund_due: '0.00',
      charges: [
        { charge_id: 'c1', kind: 'overdue', label: 'Overdue fine', description: '5 days overdue', title: 'Letters home',
          copy: 'v.1', charged_on: '2026-11-28', amount: '1.25', outstanding: '0.50' },
        { charge_id: 'c2', kind: 'manual', label: 'Charge', description: 'Replacement card', title: null, copy: null,
          charged_on: '2026-11-30', amount: '5.00', outstanding: '5.00' },
      ],
    });
    const { container } = renderAt('/c/lib/library/patron/account');
    const owed = await screen.findByRole('region', { name: 'What you owe' });
    expect(owed).toHaveTextContent('You owe the library £5.50. Please pay at the library.');
    const items = within(owed).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent(/Overdue fine: 5 days overdue.*Letters home, v\.1.*Charged Nov 28, 2026.*£0\.50.*of £1\.25/);
    expect(items[1]).toHaveTextContent(/Charge: Replacement card.*£5\.00$/);
    expect(screen.getByText(/before you renew loans/)).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });
});

describe('money owed back', () => {
  it('says what the library owes them back, with or without anything owed', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    patrons.getMyLibraryCharges.mockResolvedValue({ currency: 'GBP', balance: '0.00', limit: null, refund_due: '20.00', charges: [] });
    const { container } = renderAt('/c/lib/library/patron/account');
    const back = await screen.findByRole('region', { name: 'Money owed back to you' });
    expect(back).toHaveTextContent('The library owes you £20.00 back, for an item charged as lost that came back. Please ask at the library.');
    expect(back).not.toHaveTextContent('You owe the library');
    expect((await checkA11y(container)).violations).toEqual([]);
  });
});

describe('signing in with a card and PIN', () => {
  it('is offered where the library allows it, and goes to the account', async () => {
    signedIn(null, OPEN_DAILY, WITH_PINS);
    patrons.signInWithLibraryPatronPin.mockResolvedValue(ADA);
    const { container } = renderAt('/c/lib/library/patron/sign-in');
    const withPin = await screen.findByRole('region', { name: 'With your card and PIN' });
    expect(screen.getByRole('region', { name: 'With a link sent to your email' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(withPin).getByRole('button', { name: 'Sign in' }));
    expect(within(withPin).getByText('Enter the number on your library card.')).toBeInTheDocument();
    fireEvent.change(within(withPin).getByLabelText('Library card number'), { target: { value: ' R-1 ' } });
    fireEvent.click(within(withPin).getByRole('button', { name: 'Sign in' }));
    expect(within(withPin).getByText('Enter your PIN.')).toBeInTheDocument();
    expect(patrons.signInWithLibraryPatronPin).not.toHaveBeenCalled();
    fireEvent.change(within(withPin).getByLabelText('PIN'), { target: { value: '2468' } });
    fireEvent.click(within(withPin).getByRole('button', { name: 'Sign in' }));
    await waitFor(() => expect(patrons.signInWithLibraryPatronPin).toHaveBeenCalledWith('lib', 'R-1', '2468'));
    await waitFor(() => expect(screen.getAllByTestId('where').at(-1)).toHaveTextContent('/c/lib/library/patron/account'));
  });

  it('says when they do not match, and clears the PIN', async () => {
    signedIn(null, OPEN_DAILY, WITH_PINS);
    patrons.signInWithLibraryPatronPin.mockRejectedValue(
      new ApiError("That card number and PIN don't match. Check them and try again.", 400, 'wrong_pin'),
    );
    renderAt('/c/lib/library/patron/sign-in');
    const withPin = await screen.findByRole('region', { name: 'With your card and PIN' });
    fireEvent.change(within(withPin).getByLabelText('Library card number'), { target: { value: 'R-1' } });
    fireEvent.change(within(withPin).getByLabelText('PIN'), { target: { value: '0000' } });
    fireEvent.click(within(withPin).getByRole('button', { name: 'Sign in' }));
    expect(await within(withPin).findByRole('alert')).toHaveTextContent("That card number and PIN don't match.");
    expect(within(withPin).getByLabelText('PIN')).toHaveValue('');
  });

  it('is not offered where the library signs in by link only', async () => {
    renderAt('/c/lib/library/patron/sign-in');
    expect(await screen.findByLabelText('Email address')).toBeInTheDocument();
    expect(screen.queryByLabelText('Library card number')).not.toBeInTheDocument();
    expect(screen.getByText(/There is no password/)).toBeInTheDocument();
  });
});

describe('choosing a PIN on the account page', () => {
  const session = (patron: LibraryPatronIdentity, signedInWith: 'link' | 'pin', features = WITH_PINS) => {
    patrons.getLibraryPatronSession.mockResolvedValue({
      enabled: true, features, note: NOTE, closed: OPEN_DAILY, patron, signed_in_with: signedInWith,
    });
    patrons.getMyLibraryLoans.mockResolvedValue({ patron, cannot_renew: null, loans: [] });
  };

  it('signed in by link, a patron chooses one without the current one', async () => {
    session(ADA, 'link');
    patrons.chooseMyLibraryPatronPin.mockResolvedValue({ ...ADA, has_pin: true });
    const { container } = renderAt('/c/lib/library/patron/account');
    const mine = await screen.findByRole('region', { name: 'Your PIN' });
    expect(mine).toHaveTextContent('Choose a PIN to sign in with your card number next time.');
    fireEvent.click(within(mine).getByRole('button', { name: 'Choose a PIN' }));
    const form = within(mine).getByRole('form', { name: 'Choose a PIN' });
    expect(within(form).queryByLabelText('Current PIN')).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.change(within(form).getByLabelText('New PIN'), { target: { value: '1357' } });
    fireEvent.change(within(form).getByLabelText('New PIN again'), { target: { value: '1358' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save PIN' }));
    expect(within(form).getByRole('alert')).toHaveTextContent('The two new PINs are not the same.');
    fireEvent.change(within(form).getByLabelText('New PIN again'), { target: { value: '1357' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save PIN' }));
    await waitFor(() => expect(patrons.chooseMyLibraryPatronPin).toHaveBeenCalledWith('lib', '1357', null));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Your PIN is saved.'));
  });

  it('signed in with a PIN, the current one is needed, and a wrong one is said', async () => {
    session({ ...ADA, has_pin: true }, 'pin');
    patrons.chooseMyLibraryPatronPin.mockRejectedValue(new ApiError('That is not your current PIN.', 400, 'wrong_pin'));
    renderAt('/c/lib/library/patron/account');
    const mine = await screen.findByRole('region', { name: 'Your PIN' });
    expect(mine).toHaveTextContent('You can sign in with your card number and PIN.');
    fireEvent.click(within(mine).getByRole('button', { name: 'Change your PIN' }));
    const form = within(mine).getByRole('form', { name: 'Change your PIN' });
    fireEvent.change(within(form).getByLabelText('New PIN'), { target: { value: '1357' } });
    fireEvent.change(within(form).getByLabelText('New PIN again'), { target: { value: '1357' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save PIN' }));
    expect(within(form).getByRole('alert')).toHaveTextContent('Enter your current PIN.');
    fireEvent.change(within(form).getByLabelText('Current PIN'), { target: { value: '0000' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save PIN' }));
    await waitFor(() => expect(patrons.chooseMyLibraryPatronPin).toHaveBeenCalledWith('lib', '1357', '0000'));
    expect(await within(form).findByRole('alert')).toHaveTextContent('That is not your current PIN.');
    expect(within(form).getByLabelText('Current PIN')).toHaveValue('');
  });

  it('is not offered where the library signs in by link only', async () => {
    session(ADA, 'link', REQUESTS_ONLY);
    renderAt('/c/lib/library/patron/account');
    await screen.findByRole('heading', { name: 'My account' });
    expect(screen.queryByRole('region', { name: 'Your PIN' })).not.toBeInTheDocument();
  });
});

describe('signing in with the library\'s sign-in service', () => {
  const SERVICE = { label: 'Statewide sign-in', linked: false };
  const withService = (patron: LibraryPatronIdentity | null, service = SERVICE, signedInWith: 'oidc' | 'pin' | null = null) =>
    patrons.getLibraryPatronSession.mockResolvedValue({
      enabled: true, features: REQUESTS_ONLY, note: NOTE, closed: OPEN_DAILY, patron,
      signed_in_with: signedInWith, sign_in_service: service,
    });

  it('offers it on the sign-in page, and says why someone came back unsigned', async () => {
    withService(null);
    const { container } = renderAt('/c/lib/library/patron/sign-in?service_error=not_linked');
    const link = await screen.findByRole('link', { name: 'Sign in with Statewide sign-in' });
    expect(link).toHaveAttribute('href', '/api/discover/lib/library/patron/oidc/start');
    expect(screen.getByRole('alert')).toHaveTextContent(
      "Your Statewide sign-in account isn't linked to a library card yet.");
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('is not offered when the library has none', async () => {
    signedIn(null);
    renderAt('/c/lib/library/patron/sign-in');
    await screen.findByRole('heading', { name: 'Sign in to your library account' });
    expect(screen.queryByRole('link', { name: /Sign in with/ })).not.toBeInTheDocument();
  });

  it('offers linking it on the account page', async () => {
    withService(ADA);
    renderAt('/c/lib/library/patron/account');
    const section = await screen.findByRole('region', { name: 'Signing in with Statewide sign-in' });
    expect(within(section).getByRole('link', { name: 'Link my Statewide sign-in account' })).toHaveAttribute(
      'href', '/api/discover/lib/library/patron/oidc/start?link=1');

  });

  it('says it is linked after linking, then unlinks it', async () => {
    withService(ADA, { ...SERVICE, linked: true }, 'oidc');
    patrons.unlinkMySignInService.mockResolvedValue(undefined);
    const { container } = renderAt('/c/lib/library/patron/account?linked=1');
    const section = await screen.findByRole('region', { name: 'Signing in with Statewide sign-in' });
    expect(within(section).getByText('Linked: next time you can sign in with Statewide sign-in.')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(section).getByRole('button', { name: 'Unlink my Statewide sign-in account' }));
    await waitFor(() => expect(patrons.unlinkMySignInService).toHaveBeenCalledWith('lib'));
  });

  it("says why linking didn't work", async () => {
    withService(ADA);
    renderAt('/c/lib/library/patron/account?service_error=linked_elsewhere');
    const section = await screen.findByRole('region', { name: 'Signing in with Statewide sign-in' });
    expect(within(section).getByRole('alert')).toHaveTextContent('That Statewide sign-in account is linked to another library card.');
  });

  it('signs out of the service too, where it gives the way', async () => {
    withService(ADA, { ...SERVICE, linked: true }, 'oidc');
    patrons.libraryPatronSignOut.mockResolvedValue('https://login.example.gov/logout?client_id=x');
    const assign = vi.fn();
    const original = window.location;
    Object.defineProperty(window, 'location', { configurable: true, value: { ...original, assign } });
    try {
      renderAt('/c/lib/library/patron/account');
      fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }));
      await waitFor(() => expect(assign).toHaveBeenCalledWith('https://login.example.gov/logout?client_id=x'));
    } finally {
      Object.defineProperty(window, 'location', { configurable: true, value: original });
    }
  });
});

describe('keeping focus where the patron is', () => {
  // A keyboard user presses a button that has focus; fireEvent.click alone
  // doesn't move focus, so each button is focused first.
  const press = (button: HTMLElement) => { button.focus(); fireEvent.click(button); };

  it('a hold form takes focus, gives it back when cancelled, and hands it to what happened', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    catalog.getPublicLibraryRecord.mockResolvedValue({ ...RECORD, requests_enabled: false, holds_enabled: true });
    patrons.placeMyLibraryHold.mockResolvedValue(hold('h9', 'waiting', { queue_position: 2 }));
    renderAt('/c/lib/library/r1');
    press(await screen.findByRole('button', { name: 'Place a hold' }));
    const form = screen.getByRole('form', { name: 'Place a hold' });
    expect(within(form).getByLabelText('Not needed after (optional)')).toHaveFocus();
    press(within(form).getByRole('button', { name: 'Cancel' }));
    expect(screen.getByRole('button', { name: 'Place a hold' })).toHaveFocus();
    press(screen.getByRole('button', { name: 'Place a hold' }));
    press(within(screen.getByRole('form', { name: 'Place a hold' })).getByRole('button', { name: 'Place hold' }));
    const placed = await screen.findByText(/Hold placed\. You are number 2 in the queue\./);
    await waitFor(() => expect(placed.closest('[role="status"]')).toHaveFocus());
  });

  it('a request form does the same', async () => {
    signedIn();
    patrons.placeMyLibraryRequest.mockResolvedValue(request('q1', 'pending'));
    renderAt('/c/lib/library/r1');
    press(await screen.findByRole('button', { name: 'Request v.1' }));
    expect(within(screen.getByRole('form', { name: 'Request v.1' })).getByLabelText('The day you will come (optional)')).toHaveFocus();
    press(within(screen.getByRole('form', { name: 'Request v.1' })).getByRole('button', { name: 'Cancel' }));
    expect(screen.getByRole('button', { name: 'Request v.1' })).toHaveFocus();
    press(screen.getByRole('button', { name: 'Request v.1' }));
    press(within(screen.getByRole('form', { name: 'Request v.1' })).getByRole('button', { name: 'Send request' }));
    const sent = await screen.findByText(/^Requested\./);
    await waitFor(() => expect(sent.closest('[role="status"]')).toHaveFocus());
  });

  it('a last renewal leaves focus on the loan, not the page', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    patrons.getMyLibraryLoans.mockResolvedValue({ patron: ADA, cannot_renew: null, loans: [loan('l1')] });
    patrons.renewMyLibraryLoan.mockImplementation(async () => {
      // Renewed as often as allowed: the list comes back without Renew.
      patrons.getMyLibraryLoans.mockResolvedValue({
        patron: ADA, cannot_renew: null, loans: [loan('l1', { renewals: 2, can_renew: false })],
      });
      return loan('l1', { renewals: 2, can_renew: false });
    });
    renderAt('/c/lib/library/patron/account');
    const onLoan = await screen.findByRole('region', { name: 'On loan' });
    press(within(onLoan).getByRole('button', { name: 'Renew: Letters home' }));
    await waitFor(() => expect(within(onLoan).queryByRole('button')).not.toBeInTheDocument());
    await waitFor(() => expect(within(onLoan).getByRole('link', { name: 'Letters home' })).toHaveFocus());
  });

  it('cancelling a hold: the question takes focus, Keep it gives it back, a cancelled hold leaves it on Holds', async () => {
    signedIn(ADA, OPEN_DAILY, EVERYTHING);
    patrons.getMyLibraryHolds.mockResolvedValue({ patron: ADA, cannot_hold: null, pickup_days: 5, open: [hold('h2', 'waiting')], closed: [] });
    patrons.cancelMyLibraryHold.mockImplementation(async () => {
      patrons.getMyLibraryHolds.mockResolvedValue({ patron: ADA, cannot_hold: null, pickup_days: 5, open: [], closed: [] });
      return hold('h2', 'cancelled');
    });
    renderAt('/c/lib/library/patron/account');
    const holds = await screen.findByRole('region', { name: 'Holds' });
    press(within(holds).getByRole('button', { name: 'Cancel hold: Letters home' }));
    expect(within(holds).getByRole('button', { name: 'Keep it' })).toHaveFocus();
    press(within(holds).getByRole('button', { name: 'Keep it' }));
    expect(within(holds).getByRole('button', { name: 'Cancel hold: Letters home' })).toHaveFocus();
    press(within(holds).getByRole('button', { name: 'Cancel hold: Letters home' }));
    press(within(holds).getByRole('button', { name: 'Cancel the hold' }));
    await waitFor(() => expect(within(holds).queryByRole('listitem')).not.toBeInTheDocument());
    await waitFor(() => expect(within(holds).getByRole('heading', { name: 'Holds' })).toHaveFocus());
  });

  it('a cancelled request leaves focus on Open', async () => {
    signedIn();
    patrons.getMyLibraryRequests.mockResolvedValue({ patron: ADA, open: [request('q1', 'pending')], closed: [] });
    patrons.cancelMyLibraryRequest.mockImplementation(async () => {
      patrons.getMyLibraryRequests.mockResolvedValue({ patron: ADA, open: [], closed: [request('q1', 'cancelled')] });
      return request('q1', 'cancelled');
    });
    renderAt('/c/lib/library/patron/account');
    const open = await screen.findByRole('region', { name: 'Open' });
    press(within(open).getByRole('button', { name: 'Cancel request: Letters home' }));
    await waitFor(() => expect(within(open).queryByRole('button')).not.toBeInTheDocument());
    await waitFor(() => expect(within(open).getByRole('heading', { name: 'Open' })).toHaveFocus());
  });

  it('the PIN form takes focus and gives it back', async () => {
    patrons.getLibraryPatronSession.mockResolvedValue({
      enabled: true, features: WITH_PINS, note: NOTE, closed: OPEN_DAILY, patron: ADA, signed_in_with: 'link',
    });
    renderAt('/c/lib/library/patron/account');
    const mine = await screen.findByRole('region', { name: 'Your PIN' });
    press(within(mine).getByRole('button', { name: 'Choose a PIN' }));
    expect(within(mine).getByLabelText('New PIN')).toHaveFocus();
    press(within(mine).getByRole('button', { name: 'Cancel' }));
    expect(within(mine).getByRole('button', { name: 'Choose a PIN' })).toHaveFocus();
  });

  it('unlinking the sign-in service leaves focus on linking it again', async () => {
    patrons.getLibraryPatronSession.mockResolvedValue({
      enabled: true, features: REQUESTS_ONLY, note: NOTE, closed: OPEN_DAILY, patron: ADA,
      signed_in_with: 'pin', sign_in_service: { label: 'Statewide sign-in', linked: true },
    });
    patrons.unlinkMySignInService.mockImplementation(async () => {
      patrons.getLibraryPatronSession.mockResolvedValue({
        enabled: true, features: REQUESTS_ONLY, note: NOTE, closed: OPEN_DAILY, patron: ADA,
        signed_in_with: 'pin', sign_in_service: { label: 'Statewide sign-in', linked: false },
      });
    });
    renderAt('/c/lib/library/patron/account');
    const section = await screen.findByRole('region', { name: 'Signing in with Statewide sign-in' });
    press(within(section).getByRole('button', { name: 'Unlink my Statewide sign-in account' }));
    await waitFor(() => expect(screen.getByRole('link', { name: 'Link my Statewide sign-in account' })).toHaveFocus());
  });
});
