/** The pages for interlibrary loan's readers. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { HelmetProvider } from 'react-helmet-async';
import BorrowLayout from '../../pages/borrow/BorrowLayout';
import BorrowMinePage from '../../pages/borrow/BorrowMinePage';
import BorrowRequestPage from '../../pages/borrow/BorrowRequestPage';
import BorrowSearchPage from '../../pages/borrow/BorrowSearchPage';
import { readerSentence, readerStatus, stageOf } from '../../pages/borrow/readerText';
import * as illApi from '../../lib/api/ill';
import * as readersApi from '../../lib/api/illReaders';
import { ApiError } from '../../lib/apiClient';
import type { IllHolding, IllTitle } from '../../lib/api/ill';
import type { IllStatus } from '../../lib/api/illRequests';
import type { Reader, ReaderLibrary, ReaderRequest } from '../../lib/api/illReaders';
import { checkA11y } from '../a11y';

vi.mock('../../lib/api/ill', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/ill')>()),
  searchIll: vi.fn(),
}));
vi.mock('../../lib/api/illReaders', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/illReaders')>()),
  getReaderPages: vi.fn(), getReaderSession: vi.fn(), readerSignIn: vi.fn(), readerSignOut: vi.fn(), emailReaderLinks: vi.fn(),
  placeReaderRequest: vi.fn(), getMyReaderRequests: vi.fn(), getReaderRequest: vi.fn(), doToReaderRequest: vi.fn(),
}));

const ill = vi.mocked(illApi);
const api = vi.mocked(readersApi);

const library = (id: string, name: string, extra: Partial<ReaderLibrary> = {}): ReaderLibrary => ({
  library_id: id, name, city: null, state: null, phone: null, email: null, website: null, closed_until: null,
  requests: true, checks_cards: false, ...extra,
});
/** Maple's system checks cards, Oak's doesn't, and Pine's readers ask its staff. */
const MAPLE = library('maple', 'Maple Library', { checks_cards: true, phone: '555 0100', email: 'ask@example.org' });
const OAK = library('oak', 'Oak Library');
const PINE = library('pine', 'Pine Library', { requests: false, closed_until: '2026-12-26' });
const ADA: Reader = { library_id: 'maple', library: 'Maple Library', card: '29', name: 'Ada', email: 'ada@example.org', phone: null };

const request = (extra: Partial<ReaderRequest> = {}): ReaderRequest => ({
  request_id: 'r1', number: 12, status: 'asking', title: 'Emma', author: 'Austen, Jane', format_label: 'Book', year: 1999,
  library: MAPLE, lender: null, needed_by: null, due_on: null, overdue: false, collected: false, renewal: null,
  asked_at: '2026-12-08T09:00:00Z', closed_at: null, may: [], ...extra,
});

const holding = (of: ReaderLibrary, extra: Partial<IllHolding> = {}): IllHolding => ({
  library_id: of.library_id, library: of.name, code: of.library_id, connection_id: 'c', record_id: '1', call_number: 'FIC',
  location: 'Upstairs', copies: 1, available: 1, status: 'available', due: null, checked: true, as_of: null, ...extra,
});
const title = (name: string, holdings: IllHolding[]): IllTitle => ({
  key: name, title: name, subtitle: 'a novel', author: 'Austen, Jane', format: 'book', format_label: 'Book', year: 1999,
  first_year: 1999, edition: null, publisher: 'Penguin', language: null, isbns: ['9780000000001'], lccn: null, oclc: '55',
  summary: null, subjects: [], holdings, libraries: holdings.length, available_at: 1,
});
const finds = (...titles: IllTitle[]) => ill.searchIll.mockImplementation(async (_at, _q, onResults) => onResults({
  titles, total: titles.length, searching: 0, more: false, done: true,
  catalogs: [{ connection_id: 'c', name: 'Maple', shared: false, state: 'found', found: 1, shown: 1, message: null }],
}));

function Where() {
  const { pathname, search, hash } = useLocation();
  return <output data-testid="where">{pathname + search + hash}</output>;
}

function renderAt(path = '') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <HelmetProvider>
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[`/borrow/group${path}`]}>
          <Routes>
            <Route path="/borrow/:orgSlug" element={<BorrowLayout />}>
              <Route index element={<BorrowSearchPage />} />
              <Route path="mine" element={<BorrowMinePage />} />
              <Route path="requests/:requestId" element={<BorrowRequestPage />} />
            </Route>
          </Routes>
          <Where />
        </MemoryRouter>
      </QueryClientProvider>
    </HelmetProvider>,
  );
}
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const where = () => screen.getByTestId('where');
const signedIn = () => api.getReaderSession.mockResolvedValue({ reader: ADA });
/** The card a title found is on. */
const found = async (name: string) => (await screen.findByRole('heading', { name: new RegExp(`^${name}`), level: 3 })).closest('li')!;

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  api.getReaderPages.mockResolvedValue({ name: 'Group of Libraries', note: 'It’s free.', libraries: [MAPLE, OAK, PINE] });
  api.getReaderSession.mockResolvedValue({ reader: null });
  api.getMyReaderRequests.mockResolvedValue({ items: [] });
  api.getReaderRequest.mockResolvedValue(request());
});
afterEach(() => window.localStorage.clear());

describe('searching', () => {
  it('needs nothing of anyone', async () => {
    const { container } = renderAt();
    expect(await screen.findByRole('heading', { name: 'Borrow from any library', level: 1 })).toBeInTheDocument();
    expect(screen.getByText(/Search all 3 libraries at once/)).toBeInTheDocument();
    expect(screen.getByText('It’s free.')).toBeInTheDocument();
    await waitFor(() => expect(document.title).toBe('Borrow from any library · Group of Libraries'));
    expect((await checkA11y(container)).violations).toEqual([]);
    finds(title('Emma', [holding(OAK)]));
    type('Title, author, subject or ISBN', 'emma');
    click('Search');
    expect(where()).toHaveTextContent('/borrow/group?q=emma');
    const emma = await found('Emma');
    expect(ill.searchIll.mock.calls[0][0]).toBe('/borrow/group/search');
    expect(within(emma).getByRole('button', { name: 'Ask for it' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('remembers which library is theirs, and nothing else', async () => {
    const first = renderAt();
    fireEvent.change(await screen.findByLabelText('Your library'), { target: { value: 'oak' } });
    expect([window.localStorage.length, window.localStorage.getItem('borrow-library:group')]).toEqual([1, 'oak']);
    first.unmount();
    renderAt();
    expect(await screen.findByLabelText('Your library')).toHaveValue('oak');
  });

  it('says when their own library has it', async () => {
    window.localStorage.setItem('borrow-library:group', 'oak');
    finds(
      title('In', [holding(OAK), holding(MAPLE)]),
      title('Out', [holding(OAK, { status: 'out' }), holding(MAPLE)]),
      title('Only here', [holding(OAK, { status: 'out' })]),
    );
    renderAt('?q=emma');
    const here = await found('In');
    expect(here).toHaveTextContent('Oak Library has this in now. You can get it there.');
    expect(within(here).queryByRole('button', { name: 'Ask for it' })).not.toBeInTheDocument();
    const out = await found('Out');
    expect(out).toHaveTextContent('Oak Library has this too, but it’s checked out.');
    expect(within(out).getByRole('button', { name: 'Ask for it' })).toBeInTheDocument();
    expect(within(await found('Only here')).queryByRole('button', { name: 'Ask for it' })).not.toBeInTheDocument();
  });

  it('sends those whose library doesn’t take requests here to its staff', async () => {
    window.localStorage.setItem('borrow-library:group', 'pine');
    finds(title('Emma', [holding(OAK)]));
    renderAt('?q=emma');
    expect(await found('Emma')).toHaveTextContent('To borrow it from another library, ask the staff at Pine Library.');
    expect(screen.queryByRole('button', { name: 'Ask for it' })).not.toBeInTheDocument();
    expect(screen.getByText('It’s closed until after Dec 26, 2026.')).toBeInTheDocument();
  });

  it('isn’t there if the group hasn’t turned it on', async () => {
    api.getReaderPages.mockRejectedValue(new ApiError('Not found', 404));
    renderAt();
    expect(await screen.findByRole('heading', { name: 'There’s nothing here' })).toBeInTheDocument();
    expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
  });
});

describe('asking', () => {
  beforeEach(() => {
    finds(title('Emma', [holding(OAK), holding(PINE, { status: 'out' })]));
    api.placeReaderRequest.mockResolvedValue({ request: request(), key: 'the-key', emailed: true });
  });
  const open = async () => fireEvent.click(within(await found('Emma')).getByRole('button', { name: 'Ask for it' }));
  const ask = () => fireEvent.click(within(screen.getByRole('form', { name: /^Ask for/ })).getByRole('button', { name: 'Ask for it' }));

  it('for what was found, with a card and its PIN', async () => {
    const { container } = renderAt('?q=emma');
    await open();
    const form = screen.getByRole('form', { name: 'Ask for Emma' });
    const library = within(form).getByLabelText('Your library');
    expect(within(library).queryByRole('option', { name: 'Pine Library' })).not.toBeInTheDocument();
    ask();
    expect(within(form).getByRole('alert')).toHaveTextContent('Choose your library.');
    expect(library).toHaveFocus();
    expect(within(form).queryByLabelText('PIN or password')).not.toBeInTheDocument();
    fireEvent.change(library, { target: { value: 'maple' } });
    for (const [label, value, said] of [
      ['Your name', 'Ada', 'Give your name.'],
      ['Library card number', ' 29 ', 'Give your library card number.'],
      ['PIN or password', '4321', 'Give your library card’s PIN or password.'],
      ['Email', 'ada@example.org', 'Give an email address or phone number'],
    ]) {
      ask();
      expect(within(form).getByRole('alert')).toHaveTextContent(said);
      expect(within(form).getByLabelText(label)).toHaveFocus();
      fireEvent.change(within(form).getByLabelText(label), { target: { value } });
    }
    fireEvent.change(within(form).getByLabelText('Note for your library'), { target: { value: 'Large print if you can' } });
    expect((await checkA11y(container)).violations).toEqual([]);
    ask();
    expect(await screen.findByText(/You’ve asked for it\. An email with a link/)).toBeInTheDocument();
    expect(api.placeReaderRequest).toHaveBeenCalledWith('group', {
      library_id: 'maple', title: 'Emma: a novel', author: 'Austen, Jane', format: 'book', publisher: 'Penguin', year: 1999,
      edition: null, isbns: ['9780000000001'], oclc: '55', lccn: null,
      lenders: [
        { library_id: 'oak', status: 'available', call_number: 'FIC', location: 'Upstairs' },
        { library_id: 'pine', status: 'out', call_number: 'FIC', location: 'Upstairs' },
      ],
      name: 'Ada', card: '29', pin: '4321', email: 'ada@example.org', phone: null, needed_by: null, note: 'Large print if you can',
    });
    const link = screen.getByRole('link', { name: 'See where it is' });
    expect(link).toHaveAttribute('href', '/borrow/group/requests/r1#the-key');
    await waitFor(() => expect(link).toHaveFocus());
    expect(within(await found('Emma')).queryByRole('button', { name: 'Ask for it' })).not.toBeInTheDocument();
  });

  it('asks again for the PIN if it’s wrong', async () => {
    window.localStorage.setItem('borrow-library:group', 'maple');
    api.placeReaderRequest.mockReset().mockRejectedValue(new ApiError('That card number and PIN don’t match.', 422));
    renderAt('?q=emma');
    await open();
    // It was chosen above.
    expect(within(screen.getByRole('form', { name: 'Ask for Emma' })).queryByLabelText('Your library')).not.toBeInTheDocument();
    type('Your name', 'Ada');
    type('Library card number', '29');
    type('PIN or password', '1');
    type('Phone', '555 0199');
    ask();
    expect(await screen.findByText('That card number and PIN don’t match.')).toBeInTheDocument();
    expect(screen.getByLabelText('PIN or password')).toHaveValue('');
    expect(screen.getByLabelText('Library card number')).toHaveValue('29');
  });

  it('says what is wrong with a day or an address', async () => {
    window.localStorage.setItem('borrow-library:group', 'maple');
    renderAt('?q=emma');
    await open();
    type('Your name', 'Ada');
    type('Library card number', '29');
    type('PIN or password', '4321');
    type('Email', 'ada@example');
    ask();
    expect(screen.getByText('Give your whole email address.')).toBeInTheDocument();
    type('Email', 'ada@example.org');
    type('Needed by (if it matters)', '2020-01-01');
    ask();
    expect(screen.getByText('The day you need it by has passed.')).toBeInTheDocument();
    expect(api.placeReaderRequest).not.toHaveBeenCalled();
    click('Cancel');
    expect(within(await found('Emma')).getByRole('button', { name: 'Ask for it' })).toHaveFocus();
  });

  it('asks those signed in for nothing it knows', async () => {
    signedIn();
    renderAt('?q=emma');
    expect(await screen.findByText('Maple Library', { selector: 'span' })).toBeInTheDocument();
    await open();
    const form = screen.getByRole('form', { name: 'Ask for Emma' });
    expect(form).toHaveTextContent('Ada, Maple Library');
    expect(within(form).queryByLabelText('Library card number')).not.toBeInTheDocument();
    expect(within(form).getByLabelText('Email')).toHaveValue('ada@example.org');
    ask();
    await screen.findByText(/You’ve asked for it/);
    const sent = api.placeReaderRequest.mock.lastCall![1];
    expect(sent).toMatchObject({ library_id: 'maple', email: 'ada@example.org' });
    expect(sent).not.toHaveProperty('card');
    expect(sent).not.toHaveProperty('pin');
  });

  it('asks who they are if they’ve been signed out since', async () => {
    signedIn();
    api.placeReaderRequest.mockReset().mockRejectedValue(new ApiError('Give your name and library card number', 422));
    window.localStorage.setItem('borrow-library:group', 'maple');
    renderAt('?q=emma');
    await screen.findByText('Signed in as Ada');
    await open();
    api.getReaderSession.mockResolvedValue({ reader: null });
    ask();
    expect(await screen.findByLabelText('Library card number')).toBeInTheDocument();
    expect(screen.getByText('Give your name and library card number')).toBeInTheDocument();
  });

  it('for what wasn’t found', async () => {
    window.localStorage.setItem('borrow-library:group', 'oak');
    const { container } = renderAt();
    const section = await screen.findByRole('region', { name: 'Can’t find it?' });
    fireEvent.click(within(section).getByRole('button', { name: 'Ask for it' }));
    const form = screen.getByRole('form', { name: 'Ask for something else' });
    const fill = (label: string, value: string) => fireEvent.change(within(form).getByLabelText(label), { target: { value } });
    ask();
    expect(within(form).getByRole('alert')).toHaveTextContent('Give the title.');
    expect(within(form).queryByRole('option', { name: /E-book/i })).not.toBeInTheDocument();
    fill('Title', 'A rare thing');
    fill('Year (if it matters)', '99');
    fill('Your name', 'Ada');
    fill('Library card number', '29');
    fill('Phone', '555 0199');
    ask();
    expect(within(form).getByRole('alert')).toHaveTextContent('four digits');
    fill('Year (if it matters)', '1999');
    fill('ISBN (if you have it)', ' 978 ');
    expect((await checkA11y(container)).violations).toEqual([]);
    api.placeReaderRequest.mockResolvedValue({ request: request({ title: 'A rare thing' }), key: 'k', emailed: false });
    ask();
    expect(await within(section).findByText(/You’ve asked for “A rare thing”/)).not.toHaveTextContent('email');
    expect(api.placeReaderRequest.mock.lastCall![1]).toMatchObject({
      library_id: 'oak', title: 'A rare thing', author: null, year: 1999, isbns: ['978'], lenders: [], pin: null, phone: '555 0199',
    });
    // And for another.
    expect(within(section).getByRole('button', { name: 'Ask for it' })).toBeInTheDocument();
  });
});

describe('what has been asked for', () => {
  it('is seen once signed in', async () => {
    api.readerSignIn.mockRejectedValueOnce(new ApiError('That card number and PIN don’t match.', 422)).mockResolvedValue({ reader: ADA });
    api.getMyReaderRequests.mockResolvedValue({ items: [
      request({ status: 'received', due_on: '2027-01-05' }),
      request({ request_id: 'r2', title: 'Persuasion', status: 'done' }),
    ] });
    const { container } = renderAt('/mine');
    const form = await screen.findByRole('form', { name: 'Sign in' });
    expect((await checkA11y(container)).violations).toEqual([]);
    // Only those whose cards can be checked.
    expect(within(form).getAllByRole('option').map((o) => o.textContent)).toEqual(['Choose your library', 'Maple Library']);
    const go = () => fireEvent.click(within(form).getByRole('button', { name: 'Sign in' }));
    go();
    expect(within(form).getByRole('alert')).toHaveTextContent('Choose your library.');
    fireEvent.change(within(form).getByLabelText('Your library'), { target: { value: 'maple' } });
    go();
    expect(within(form).getByRole('alert')).toHaveTextContent('Give your library card number.');
    type('Library card number', ' 29 ');
    go();
    expect(within(form).getByRole('alert')).toHaveTextContent('Give your PIN or password.');
    type('PIN or password', '1');
    go();
    await waitFor(() => expect(within(form).getByRole('alert')).toHaveTextContent('don’t match'));
    expect(screen.getByLabelText('PIN or password')).toHaveValue('');
    type('PIN or password', '4321');
    go();
    expect(await screen.findByText('Signed in as Ada')).toBeInTheDocument();
    expect(api.readerSignIn).toHaveBeenLastCalledWith('group', 'maple', '29', '4321');
    const now = await screen.findByRole('region', { name: 'Now' });
    expect(within(now).getByRole('link', { name: 'Emma' })).toHaveAttribute('href', '/borrow/group/requests/r1');
    expect(now).toHaveTextContent('Here for you. It’s at Maple Library, ready for you. It’s due back there on Jan 5, 2027.');
    expect(screen.getByRole('region', { name: 'Before' })).toHaveTextContent('Persuasion');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('may be nothing', async () => {
    signedIn();
    renderAt('/mine');
    expect(await screen.findByText(/You aren’t waiting for anything/)).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Before' })).not.toBeInTheDocument();
  });

  it('needs signing in again after a while', async () => {
    signedIn();
    api.getMyReaderRequests.mockRejectedValue(new ApiError('Sign in to see what you’ve asked for', 401));
    renderAt('/mine');
    expect(await screen.findByRole('form', { name: 'Sign in' })).toBeInTheDocument();
    expect(screen.queryByText(/Signed in as/)).not.toBeInTheDocument();
  });

  it('is emailed as links to those who can’t sign in', async () => {
    api.getReaderPages.mockResolvedValue({ name: 'Group', note: null, libraries: [OAK] });
    api.emailReaderLinks.mockRejectedValueOnce(new ApiError('Try again in an hour', 429)).mockResolvedValue({ message: 'If you’re waiting for anything, links are on their way.' });
    renderAt('/mine');
    await screen.findByRole('form', { name: 'Have links emailed' });
    expect(screen.queryByRole('form', { name: 'Sign in' })).not.toBeInTheDocument();
    click('Email me');
    expect(screen.getByRole('alert')).toHaveTextContent('whole email address');
    type('Email', 'ada@example.org');
    click('Email me');
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Try again in an hour'));
    click('Email me');
    expect(await screen.findByText(/links are on their way/)).toBeInTheDocument();
    expect(api.emailReaderLinks).toHaveBeenLastCalledWith('group', 'ada@example.org');
  });

  it('isn’t left for whoever is next', async () => {
    signedIn();
    api.readerSignOut.mockRejectedValueOnce(new Error('No network')).mockResolvedValue({ reader: null });
    renderAt('/requests/r1');
    await screen.findByRole('heading', { name: 'Emma' });
    click('Sign out');
    expect(await screen.findByRole('alert')).toHaveTextContent('You’re still signed in. Try again.');
    click('Sign out');
    await waitFor(() => expect(where()).toHaveTextContent(/^\/borrow\/group$/));
    expect(screen.queryByText('Emma')).not.toBeInTheDocument();
    expect(screen.queryByText(/Signed in as/)).not.toBeInTheDocument();
  });
});

describe('one request', () => {
  it('is seen by its link', async () => {
    const { container } = renderAt('/requests/r1#the-key');
    expect(await screen.findByRole('heading', { name: 'Emma', level: 1 })).toBeInTheDocument();
    expect(api.getReaderRequest).toHaveBeenCalledWith('group', 'r1', 'the-key');
    expect(screen.getByRole('region', { name: 'Asking other libraries' })).toHaveTextContent('No library has said yes yet.');
    expect(screen.getByRole('list', { name: 'How far it has got' }).querySelector('[aria-current]')).toHaveTextContent('Requested');
    expect(screen.getByRole('link', { name: '555 0100' })).toHaveAttribute('href', 'tel:5550100');
    expect(screen.getByRole('link', { name: 'ask@example.org' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('isn’t seen by others', async () => {
    api.getReaderRequest.mockRejectedValue(new ApiError('That link doesn’t work any more', 404));
    renderAt('/requests/r1#wrong');
    expect(await screen.findByRole('heading', { name: 'That request isn’t here' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /have a new link emailed/ })).toHaveAttribute('href', '/borrow/group/mine');
  });

  it('can be cancelled, if they’re sure', async () => {
    api.getReaderRequest.mockResolvedValue(request({ may: ['cancel'], needed_by: '2027-01-15' }));
    api.doToReaderRequest.mockRejectedValueOnce(new ApiError('It’s been sent already', 409)).mockResolvedValue(request({ status: 'cancelled' }));
    renderAt('/requests/r1#the-key');
    expect(await screen.findByText('You need it by Jan 15, 2027.')).toBeInTheDocument();
    click('I don’t want it any more');
    expect(within(screen.getByRole('group', { name: 'Cancel your request for it?' })).getByRole('button', { name: 'Yes, cancel it' })).toHaveFocus();
    click('No, keep it');
    expect(screen.getByRole('button', { name: 'I don’t want it any more' })).toHaveFocus();
    expect(api.doToReaderRequest).not.toHaveBeenCalled();
    click('I don’t want it any more');
    click('Yes, cancel it');
    expect(await screen.findByRole('alert')).toHaveTextContent('It’s been sent already');
    click('Yes, cancel it');
    expect(await screen.findByRole('region', { name: 'Cancelled' })).toBeInTheDocument();
    expect(api.doToReaderRequest).toHaveBeenLastCalledWith('group', 'r1', 'the-key', 'cancel');
    expect(screen.queryByRole('list', { name: 'How far it has got' })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Emma' })).toHaveFocus());
  });

  it('can be kept for longer', async () => {
    const had = request({ status: 'received', collected: true, due_on: '2027-01-05', lender: 'Oak Library', may: ['renew'] });
    api.getReaderRequest.mockResolvedValue(had);
    api.doToReaderRequest.mockResolvedValue({ ...had, may: [], renewal: 'asked' });
    renderAt('/requests/r1');
    await act(async () => {});
    fireEvent.click(await screen.findByRole('button', { name: 'Ask to keep it for longer' }));
    expect(await screen.findByText(/You’ve asked to keep it for longer\. You’ll be told/)).toBeInTheDocument();
    expect(api.doToReaderRequest).toHaveBeenCalledWith('group', 'r1', '', 'renew');
    expect(screen.getByText('You’ve asked to keep it for longer', { selector: '[role=status]' })).toBeInTheDocument();
  });
});

describe('what readers are told', () => {
  it.each<[IllStatus, Partial<ReaderRequest>, string, string, number | null]>([
    ['review', {}, 'Requested', 'Maple Library will look at your request, then ask other libraries for it.', 0],
    ['unfilled', {}, 'Not found yet', 'No library has been able to lend it so far. Maple Library is seeing what else can be done.', 0],
    ['sending', { lender: 'Oak Library' }, 'About to be sent', 'Oak Library is going to send it to Maple Library.', 1],
    ['shipped', {}, 'On its way', 'The library lending it has sent it to Maple Library. You’ll be told when it comes.', 2],
    ['received', {}, 'Here for you', 'It’s at Maple Library, ready for you.', 3],
    ['received', { collected: true, due_on: '2027-01-05' }, 'You have it', 'Bring it back to Maple Library by Jan 5, 2027.', 3],
    ['received', { collected: true }, 'You have it', 'Bring it back to Maple Library when you’ve finished with it.', 3],
    ['received', { collected: true, overdue: true, due_on: '2026-12-01' }, 'Overdue', 'It was due back at Maple Library on Dec 1, 2026.', 3],
    ['returned', {}, 'Returned', 'It’s on its way back to the library that lent it. There’s nothing more to do.', 4],
    ['lost', {}, 'Lost', 'Maple Library can tell you more.', null],
  ])('of one that is %s', (status, extra, word, sentence, stage) => {
    const r = request({ status, ...extra });
    expect([readerStatus(r), readerSentence(r), stageOf(r)]).toEqual([word, sentence, stage]);
  });

  it('of what went wrong is what the server says, if it is meant for them', () => {
    expect(readersApi.readerMessage(new ApiError('Too many for now', 429))).toBe('Too many for now');
    expect(readersApi.readerMessage(new ApiError('The catalog is down', 503))).toBe('The catalog is down');
    for (const other of [new ApiError('Traceback', 500), new ApiError('Request failed with status 400', 400), new Error('x'), null]) {
      expect(readersApi.readerMessage(other)).toMatch(/^That didn’t work/);
    }
  });
});
