import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { HelmetProvider } from 'react-helmet-async';
import LibraryRecordPublicPage from '../../pages/discover/LibraryRecordPublicPage';
import LibraryPatronSignInPage from '../../pages/discover/libraryPatron/LibraryPatronSignInPage';
import LibraryPatronWelcomePage from '../../pages/discover/libraryPatron/LibraryPatronWelcomePage';
import LibraryPatronRequestsPage from '../../pages/discover/libraryPatron/LibraryPatronRequestsPage';
import { rememberReturn, takeReturn } from '../../pages/discover/libraryPatron/patronText';
import * as discoverApi from '../../lib/api/discover';
import * as contentApi from '../../lib/api/content';
import * as catalogApi from '../../lib/api/discoverLibrary';
import * as patronApi from '../../lib/api/discoverLibraryPatron';
import { ApiError } from '../../lib/apiClient';
import { checkA11y } from '../a11y';
import type { PublicLibraryRecord } from '../../lib/api/discoverLibrary';
import type { LibraryClosedDays, LibraryPatronIdentity, MyLibraryRequest } from '../../lib/api/discoverLibraryPatron';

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
  };
});

const catalog = vi.mocked(catalogApi);
const patrons = vi.mocked(patronApi);

const ADA: LibraryPatronIdentity = {
  display_name: 'Okafor, Ada', card_number: 'R-1', registration_current: true, registration_ends: null,
  blocked: false, blocked_until: null, block_message: null,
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
            <Route path="/c/:orgSlug/library/:recordId" element={<><LibraryRecordPublicPage /><Where /></>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </HelmetProvider>,
  );
}

const OPEN_DAILY = { weekdays: [], closures: [] };
const signedIn = (patron: LibraryPatronIdentity | null = ADA, closed: LibraryClosedDays = OPEN_DAILY) =>
  patrons.getLibraryPatronSession.mockResolvedValue({ enabled: true, note: NOTE, closed, patron });

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(discoverApi.getDiscoverInfo).mockResolvedValue({ organization_name: 'Reading Library', library_catalog: true } as never);
  vi.mocked(contentApi.getPublicMenu).mockResolvedValue({ items: [] } as never);
  catalog.getPublicLibraryRecord.mockResolvedValue(RECORD);
  signedIn(null);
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
    expect(await screen.findByText(/Signed in as Okafor, Ada/)).toBeInTheDocument();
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
    expect(screen.getByRole('link', { name: 'See my requests' })).toHaveAttribute('href', '/c/lib/library/patron/requests');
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
    patrons.getLibraryPatronSession.mockResolvedValue({ enabled: false, note: null, closed: OPEN_DAILY, patron: null });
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
    patrons.getLibraryPatronSession.mockResolvedValue({ enabled: false, note: null, closed: OPEN_DAILY, patron: null });
    renderAt('/c/lib/library/patron/sign-in');
    expect(await screen.findByRole('heading', { name: 'Requests are not available' })).toBeInTheDocument();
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
    expect(screen.getByRole('link', { name: 'Go to my requests' })).toBeInTheDocument();
  });

  it('says when the link is missing or not accepted', async () => {
    patrons.exchangeLibraryPatronSignInLink.mockRejectedValue(new ApiError('bad', 400));
    window.history.replaceState(null, '', '/c/lib/library/patron/welcome#token=used');
    renderAt('/c/lib/library/patron/welcome');
    expect(await screen.findByRole('heading', { name: 'Sign-in link not accepted' })).toBeInTheDocument();
    expect(screen.getByText(/may have been used already or expired/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Request a new sign-in link' })).toHaveAttribute('href', '/c/lib/library/patron/sign-in');
  });

  it('only goes back within this library', () => {
    rememberReturn('lib', 'https://elsewhere.example/phish');
    expect(takeReturn('lib')).toBeNull();
  });
});

describe('LibraryPatronRequestsPage', () => {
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
    renderAt('/c/lib/library/patron/requests');
    expect(await screen.findByText(/Your registration ended on .*Ask the library to renew it/)).toBeInTheDocument();
    expect(screen.getByText(/Nothing requested/)).toBeInTheDocument();
  });

  it('asks to sign in when there is no session', async () => {
    patrons.getMyLibraryRequests.mockRejectedValue(new ApiError('Sign in', 401));
    renderAt('/c/lib/library/patron/requests');
    expect(await screen.findByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/c/lib/library/patron/sign-in');
  });
});
