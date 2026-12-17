import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within, act } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import IllLibraryPage from '../../pages/library/ill/IllLibraryPage';
import IllNewRequestPage from '../../pages/library/ill/IllNewRequestPage';
import IllRequestPage from '../../pages/library/ill/IllRequestPage';
import IllRequestsPage from '../../pages/library/ill/IllRequestsPage';
import IllSearchPage from '../../pages/library/ill/IllSearchPage';
import IllSettingsPage from '../../pages/library/ill/IllSettingsPage';
import * as illApi from '../../lib/api/ill';
import * as requestsApi from '../../lib/api/illRequests';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { ApiError } from '../../lib/apiClient';
import { saveFile } from '../../lib/saveFile';
import { checkA11y } from '../a11y';
import type { IllLibrary, IllTitle } from '../../lib/api/ill';
import type { IllAttempt, IllOutside, IllRequest, IllRequestRow, IllRouteLender } from '../../lib/api/illRequests';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/ill', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/ill')>()),
  searchIll: vi.fn(), getIllMe: vi.fn(), getIllLibraries: vi.fn(), getIllLibrary: vi.fn(), getIllConnections: vi.fn(),
}));
vi.mock('../../lib/api/illRequests', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/illRequests')>()),
  getIllRequests: vi.fn(), getIllCounts: vi.fn(), getIllRequest: vi.fn(), placeIllRequest: vi.fn(), changeIllRequest: vi.fn(),
  doToIllRequest: vi.fn(), readIllMessages: vi.fn(), routeIllRequest: vi.fn(), getIllPreferences: vi.fn(),
  setIllPreferences: vi.fn(), getIllSettings: vi.fn(), changeIllSettings: vi.fn(), printIll: vi.fn(), tellIllSystem: vi.fn(),
}));
vi.mock('../../lib/saveFile', () => ({ saveFile: vi.fn() }));

const ill = vi.mocked(illApi);
const api = vi.mocked(requestsApi);
const grant = (...keys: string[]) => vi.mocked(usePermissionsHook.usePermissions).mockReturnValue({
  hasPermission: (k: string) => keys.includes(k),
} as never);

const MAPLE = { library_id: 'l1', name: 'Maple Library', code: 'MAPLE' };
const OAK = { library_id: 'l2', name: 'Oak Library', code: 'OAK' };
const PINE = { library_id: 'l3', name: 'Pine Library', code: 'PINE' };
const entry = (l: typeof MAPLE, extra: Partial<IllLibrary> = {}): IllLibrary => ({
  ...l, kind: 'public', city: 'Mapleton', state: null, lends: true, borrows: true, is_active: true, closed_until: null,
  searched: true, contact_name: null, email: null, phone: '555 0100', courier_stop: 'R2', connector_instance_id: null,
  connection_name: null, branch_codes: [], website: null, street: '1 Main St', postal_code: '00000', delivery_note: null,
  outside: false, system_id: null, system_name: null, symbol: null,
  hours: {}, lending_policy: null, loan_days: null, formats_not_lent: [], notify: 'each', closures: [], staff: [],
  admin_note: null, may_edit: true, may_manage: true, reader_requests: null, email_readers: null, checks_cards: false, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z',
  ...extra,
});

const attempt = (library: typeof MAPLE, extra: Partial<IllAttempt> = {}): IllAttempt => ({
  library, status: 'queued', call_number: null, location: null, asked_at: null, respond_by: null, answered_at: null,
  reason: null, note: null, ...extra,
});
const request = (extra: Partial<IllRequest> = {}): IllRequest => ({
  request_id: 'r1', number: 12, status: 'asking', title: 'Emma', author: 'Austen, Jane', format: 'book', format_label: 'Book',
  year: 1999, borrower: MAPLE, lender: OAK, patron_name: 'Ann Reader', sees_reader: true, placed_by: 'staff', needed_by: '2027-01-15',
  respond_by: '2026-12-14', due_on: null, overdue: false, call_number: 'FIC AUS', location: 'Upstairs', renewal: null,
  unread: false, sides: ['borrower'], to_do: [], created_at: '2026-12-08T09:00:00Z', updated_at: '2026-12-08T09:00:00Z',
  publisher: null, edition: null, isbns: ['9780000000001'], oclc: null, lccn: null, note: 'Any edition', item_barcode: null,
  renewals: 0, collected_at: null, shipped_at: null, received_at: null, returned_at: null, closed_at: null,
  patron_barcode: '29', patron_email: 'ann@example.org', patron_phone: null, staff_note: null, reader_checked: false,
  attempts: [attempt(OAK, { status: 'asked', asked_at: '2026-12-08T09:00:00Z' }), attempt(PINE)],
  events: [{ at: '2026-12-08T09:00:00Z', what: 'placed', library: null, who: 'Jo', detail: {} }],
  messages: [], usual_due_on: '2027-01-05', outside: null, may: ['lenders', 'receive', 'cancel', 'message'], ...extra,
});

function Where() {
  const { pathname, search } = useLocation();
  return <output data-testid="where">{pathname + search}</output>;
}
const where = () => screen.getByTestId('where').textContent;

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const base = '/organizations/:orgId/library/ill';
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/organizations/org/library/ill${path}`]}>
        <Routes>
          <Route path={`${base}/search`} element={<IllSearchPage />} />
          <Route path={`${base}/libraries/:libraryId`} element={<IllLibraryPage />} />
          <Route path={`${base}/requests`} element={<IllRequestsPage />} />
          <Route path={`${base}/requests/new`} element={<IllNewRequestPage />} />
          <Route path={`${base}/requests/:requestId`} element={<IllRequestPage />} />
          <Route path={`${base}/settings`} element={<IllSettingsPage />} />
        </Routes>
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
const click = (name: string, root = screen as Pick<typeof screen, 'getByRole'>) => fireEvent.click(root.getByRole('button', { name }));
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

beforeEach(() => {
  vi.resetAllMocks();
  grant('ill.view', 'ill.request', 'ill.manage');
  ill.getIllMe.mockResolvedValue({ everything: false, libraries: [{ ...MAPLE, is_manager: true }] });
  ill.getIllLibraries.mockResolvedValue({ items: [entry(MAPLE), entry(OAK), entry(PINE)], closures: [] });
  ill.getIllLibrary.mockImplementation((_o, id) => Promise.resolve(entry([MAPLE, OAK, PINE].find((l) => l.library_id === id)!)));
  ill.getIllConnections.mockResolvedValue({ items: [] });
  api.getIllRequest.mockResolvedValue(request());
  api.getIllRequests.mockResolvedValue({ items: [], total: 0 });
  api.getIllCounts.mockResolvedValue({ borrowing: { todo: 0, by_status: {} }, lending: { todo: 0, by_status: {} } });
  api.getIllPreferences.mockResolvedValue({ preferred: [], blocked: [], may_edit: true });
  api.readIllMessages.mockResolvedValue({});
});

describe('requests', () => {
  const row = (extra: Partial<IllRequest> = {}): IllRequestRow => request(extra);

  it('lists what is being borrowed, and what is being lent', async () => {
    api.getIllCounts.mockResolvedValue({
      borrowing: { todo: 0, by_status: { asking: 1, received: 1 } }, lending: { todo: 3, by_status: { asking: 3 } },
    });
    api.getIllRequests.mockResolvedValue({ total: 2, items: [
      row(), row({ request_id: 'r2', number: 13, title: 'Persuasion', status: 'received', due_on: '2026-12-01', overdue: true, renewal: 'asked', unread: true, to_do: ['borrower'] }),
    ] });
    const { container } = renderAt('/requests');
    const table = await screen.findByRole('table', { name: 'Requests to borrow' });
    const [, emma, persuasion] = within(table).getAllByRole('row');
    expect(emma).toHaveTextContent('Asking librariesanswer by Dec 14, 2026needed by Jan 15, 2027Oak LibraryAnn Reader');
    expect(emma).not.toHaveTextContent('To do');
    expect(persuasion).toHaveTextContent('To doHereoverdue: was due Dec 1, 2026more time asked forNew message');
    await waitFor(() => expect(screen.getByRole('option', { name: 'Open (2)' })).toBeInTheDocument());
    expect(screen.queryByLabelText('Library')).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(screen.getByRole('link', { name: 'Lending 3 to do' }));
    expect(where()).toContain('?side=lending');
    expect(await screen.findByRole('table', { name: 'Requests to lend' })).toHaveTextContent('To answer');
    expect(api.getIllRequests).toHaveBeenLastCalledWith('org', expect.objectContaining({ side: 'lending', show: 'open' }));
    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'asking' } });
    await waitFor(() => expect(api.getIllRequests).toHaveBeenLastCalledWith('org', expect.objectContaining({ side: 'lending', status: 'asking' })));
  });

  it('shows one library’s, a page at a time', async () => {
    ill.getIllMe.mockResolvedValue({ everything: true, libraries: [] });
    api.getIllRequests.mockResolvedValue({ total: 120, items: [row()] });
    renderAt('/requests');
    fireEvent.change(await screen.findByLabelText('Library'), { target: { value: 'l2' } });
    await waitFor(() => expect(api.getIllCounts).toHaveBeenLastCalledWith('org', 'l2'));
    await screen.findByText(/Page 1 of 3/);
    click('Older');
    await waitFor(() => expect(api.getIllRequests).toHaveBeenLastCalledWith('org', expect.objectContaining({ library: 'l2', offset: 50 })));
    click('Newer');
    await waitFor(() => expect(where()).toContain('page=1'));
  });

  it('opens the one whose number is typed or scanned', async () => {
    api.getIllRequests.mockImplementation((_o, q) => Promise.resolve(
      q.side === 'lending' && q.q === '12' ? { items: [row()], total: 1 } : { items: [], total: 0 },
    ));
    renderAt('/requests');
    type('Number, title, author or reader', 'ill 99');
    click('Find');
    expect(await screen.findByRole('alert')).toHaveTextContent('No request is number 99');
    await waitFor(() => expect(where()).toContain('q=ill+99'));
    type('Number, title, author or reader', 'emma');
    click('Find');
    await waitFor(() => expect(where()).toContain('q=emma'));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: 'Show all' }));
    expect(where()).not.toContain('q=');
    type('Number, title, author or reader', 'ILL12');
    click('Find');
    await waitFor(() => expect(where()).toBe('/organizations/org/library/ill/requests/r1'));
  });

  it('says so to someone no library has on its staff', async () => {
    ill.getIllMe.mockResolvedValue({ everything: false, libraries: [] });
    renderAt('/requests');
    expect(await screen.findByText(/You aren’t on any library’s staff yet/)).toBeInTheDocument();
  });
});

describe('a request', () => {
  it('tells the borrowing library where it is', async () => {
    const { container } = renderAt('/requests/r1');
    expect(await screen.findByRole('heading', { name: 'Emma', level: 1 })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Asking libraries' })).toHaveTextContent(
      'Maple Library would like it from Oak Library, which has until Dec 14, 2026 to answer.');
    expect(screen.getByRole('list', { name: 'How far it has got' }).querySelector('[aria-current=step]')).toHaveTextContent('Requested');
    expect(screen.getByRole('region', { name: 'Who it’s for' })).toHaveTextContent('Ann Reader');
    const asked = within(screen.getByRole('table', { name: 'Libraries asked' })).getAllByRole('row').map((r) => r.textContent);
    expect(asked[1]).toContain('Oak LibraryBeing asked');
    expect(asked[2]).toContain('Pine LibraryTo be asked');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('is answered by the library asked, and sent', async () => {
    const asked = request({ sides: ['lender'], may: ['will_send', 'ship', 'cannot', 'message'], attempts: [], patron_name: null, sees_reader: false });
    api.getIllRequest.mockResolvedValue(asked);
    api.doToIllRequest.mockResolvedValue({ ...asked, status: 'sending', may: ['ship', 'cannot'], updated_at: 'later' });
    renderAt('/requests/r1');
    const answer = await screen.findByRole('region', { name: 'To answer' });
    await waitFor(() => expect(answer).toHaveTextContent(/Send it toMaple Library\s1 Main St/));
    expect(screen.getByRole('region', { name: 'What it is' })).toHaveTextContent('Upstairs, FIC AUS');
    expect(screen.queryByRole('region', { name: 'Who it’s for' })).not.toBeInTheDocument();
    screen.getByRole('button', { name: 'We’ll send it' }).focus();
    click('We’ll send it');
    expect(await screen.findByRole('region', { name: 'To send' })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('group', { name: 'What you can do' })).toHaveFocus());
    expect(screen.getByText('Oak Library is going to send it to Maple Library.', { selector: '[role=status]' })).toBeInTheDocument();

    const strap = new Blob(['%PDF']);
    api.printIll.mockRejectedValueOnce(new ApiError('Not just now', 500)).mockResolvedValue(strap);
    click('Print a strap');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    click('Print a strap');
    await waitFor(() => expect(saveFile).toHaveBeenCalledWith(strap, 'strap-ILL12.pdf'));
    expect(api.printIll).toHaveBeenLastCalledWith('org', { kind: 'straps', requests: ['r1'] });

    api.doToIllRequest.mockResolvedValue({ ...asked, status: 'shipped', may: ['undo'], due_on: '2027-02-01', updated_at: 'later still' });
    click('We’ve sent it');
    const form = screen.getByRole('form', { name: 'We’ve sent it' });
    expect(screen.getByLabelText('Due back')).toHaveFocus();
    expect(screen.getByLabelText('Due back')).toHaveValue('2027-01-05');
    type('Due back', '2027-02-01');
    type('Its barcode', ' 3000 ');
    click('We’ve sent it', within(form));
    await waitFor(() => expect(api.doToIllRequest).toHaveBeenLastCalledWith('org', expect.objectContaining({ request_id: 'r1' }), 'ship',
      { note: null, due_on: '2027-02-01', item_barcode: '3000' }));
    expect(await screen.findByRole('region', { name: 'On its way there' })).toHaveTextContent('due back on Feb 1, 2027');
  });

  it('is refused, with why', async () => {
    api.getIllRequest.mockResolvedValue(request({ sides: ['lender'], may: ['will_send', 'cannot'] }));
    api.doToIllRequest.mockResolvedValue(request({ status: 'asking', lender: PINE, sides: [], may: [] }));
    renderAt('/requests/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'We can’t' }));
    click('Back');
    expect(screen.queryByLabelText('Why not')).not.toBeInTheDocument();
    click('We can’t');
    type('Why not', 'in_use');
    type('Note to the library that asked (optional)', 'Back in May');
    click('We can’t', within(screen.getByRole('form', { name: 'We can’t' })));
    await waitFor(() => expect(api.doToIllRequest).toHaveBeenCalledWith('org', expect.anything(), 'cannot', { note: 'Back in May', reason: 'in_use' }));
  });

  it('reads itself again when it has changed meanwhile', async () => {
    api.doToIllRequest.mockRejectedValue(new ApiError('It has changed since you looked', 409));
    api.getIllRequest.mockResolvedValueOnce(request({ may: ['receive'], status: 'shipped' }));
    renderAt('/requests/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'It has arrived' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('It has changed since you looked');
    expect(await screen.findByRole('region', { name: 'Asking libraries' })).toBeInTheDocument();
  });

  it('is asked of other libraries', async () => {
    api.doToIllRequest.mockResolvedValue(request());
    renderAt('/requests/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'Choose libraries to ask' }));
    const list = screen.getByRole('group', { name: 'Libraries still to ask, in this order' });
    expect(list).toHaveTextContent('Pine Library');
    expect(screen.getByRole('link', { name: 'search for who has it' })).toHaveAttribute('href', '/organizations/org/library/ill/search?title=Emma&request=r1');
    // The one being asked isn't among those that could be.
    expect(within(list).queryByRole('option', { name: 'Oak Library' })).not.toBeInTheDocument();
    click('Take out Pine Library');
    await waitFor(() => expect(within(list).getByRole('option', { name: 'Pine Library' })).toBeInTheDocument());
    click('Ask these');
    await waitFor(() => expect(api.doToIllRequest).toHaveBeenCalledWith('org', expect.anything(), 'lenders', { keep_order: true, lenders: [] }));
  });

  it('sees both sides’ work to someone who runs it all', async () => {
    api.getIllRequest.mockResolvedValue(request({ sides: ['borrower', 'lender'], status: 'received', due_on: '2027-01-05', renewal: 'asked', may: ['return', 'renew', 'refuse_renewal', 'lost'] }));
    renderAt('/requests/r1');
    expect(await screen.findByRole('region', { name: 'Here' })).toHaveTextContent('Maple Library has asked for more time.');
    const group = screen.getByRole('group', { name: 'What you can do' });
    expect(group).toHaveTextContent('Maple LibraryWe’ve sent it backOak LibraryGive more timeCan’t give more timeEither libraryIt’s lost');
    click('It’s lost');
    expect(screen.getByLabelText('What happened (optional)')).toHaveFocus();
  });

  it('doesn’t say who it’s for to whoever runs it all, unless they’re on its library’s staff', async () => {
    const hidden = { sees_reader: false, patron_name: null, patron_barcode: null, patron_email: null, patron_phone: null, staff_note: null };
    api.getIllRequest.mockResolvedValue(request({ ...hidden, sides: ['borrower', 'lender'], placed_by: 'patron' }));
    const { container, unmount } = renderAt('/requests/r1');
    const whom = await screen.findByRole('region', { name: 'Who it’s for' });
    expect(whom).toHaveTextContent('Only the staff of Maple Library see who it’s for.');
    // What the library lending it is told, they are too.
    expect(whom).toHaveTextContent('Needed byJan 15, 2027');
    expect(whom).toHaveTextContent('Note to the lenderAny edition');
    expect(whom).toHaveTextContent('RequestedBy the reader');
    expect(whom).not.toHaveTextContent('Not given');
    expect(within(whom).queryByRole('button', { name: 'Change' })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Name')).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    unmount();

    // With nothing else to say, that alone.
    api.getIllRequest.mockResolvedValue(request({ ...hidden, needed_by: null, note: null }));
    renderAt('/requests/r1');
    const bare = await screen.findByRole('region', { name: 'Who it’s for' });
    expect(bare).toHaveTextContent(/^Who it’s forOnly the staff of Maple Library see who it’s for\.$/);
    expect(bare.querySelector('dl')).toBeNull();
  });

  it('has who it’s for changed', async () => {
    api.changeIllRequest.mockRejectedValueOnce(new ApiError('That day has passed', 422)).mockResolvedValue(request({ patron_name: 'Bo' }));
    renderAt('/requests/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'Change' }));
    type('Name', ' Bo ');
    click('Save');
    expect(await screen.findByRole('alert')).toHaveTextContent('That day has passed');
    click('Save');
    await waitFor(() => expect(screen.getByRole('region', { name: 'Who it’s for' })).toHaveTextContent('NameBo'));
    expect(api.changeIllRequest).toHaveBeenLastCalledWith('org', 'r1', expect.objectContaining({ patron_name: 'Bo', needed_by: '2027-01-15' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Change' })).toHaveFocus());
  });

  it('has messages, read once shown', async () => {
    const said = { message_id: 'm1', at: '2026-12-08T10:00:00Z', library: 'Oak Library', who: 'Sam', side: 'lender' as const, body: 'Paperback?' };
    api.getIllRequest.mockResolvedValue(request({ unread: true, messages: [said] }));
    api.doToIllRequest.mockResolvedValue(request({ messages: [said, { ...said, message_id: 'm2', library: 'Maple Library', body: 'Either' }] }));
    renderAt('/requests/r1');
    expect(await screen.findByText('Paperback?')).toBeInTheDocument();
    await waitFor(() => expect(api.readIllMessages).toHaveBeenCalledTimes(1));
    const form = screen.getByRole('form', { name: 'New message' });
    click('Send', within(form));
    expect(within(form).getByRole('alert')).toHaveTextContent('Write the message first');
    type('Write to Oak Library', 'Either');
    click('Send', within(form));
    expect(await screen.findByText('Either', { selector: 'p' })).toBeInTheDocument();
    expect(screen.getByLabelText('Write to Oak Library')).toHaveValue('');
  });

  it('can be looked at by someone who can’t act', async () => {
    grant('ill.view');
    renderAt('/requests/r1');
    expect(await screen.findByRole('region', { name: 'Asking libraries' })).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'What you can do' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Change' })).not.toBeInTheDocument();
  });

  it('says when it can’t be found', async () => {
    api.getIllRequest.mockRejectedValue(new ApiError('Request not found', 404));
    renderAt('/requests/r1');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'All requests' })).toBeInTheDocument();
  });
});

describe('asking for something', () => {
  const lender = (l: typeof MAPLE, extra: Partial<IllRouteLender> = {}): IllRouteLender => ({
    ...l, status: 'available', call_number: 'FIC AUS', location: null, preferred: false, closed_until: null, why: null, ...extra,
  });
  const holding = (l: typeof MAPLE) => ({
    library_id: l.library_id, library: l.name, code: l.code, connection_id: 'c', record_id: '1', call_number: 'FIC AUS',
    location: null, copies: 1, available: 1, status: 'available' as const, due: null,
  });
  const EMMA: IllTitle = {
    key: 'emma', title: 'Emma', subtitle: 'a novel', author: 'Austen, Jane', format: 'book', format_label: 'Book', year: 1999,
    first_year: 1999, edition: null, publisher: null, language: null, isbns: [], lccn: null, oclc: null, summary: null,
    subjects: [], holdings: [holding(OAK), holding(PINE)], libraries: 2, available_at: 2,
  };
  const found = () => ill.searchIll.mockImplementation((_o, _q, onResults) => {
    onResults({ titles: [EMMA], total: 1, searching: 0, more: false, done: true, catalogs: [{ connection_id: 'c', name: 'Oak', shared: false, state: 'found', found: 1, shown: 1, message: null }] });
    return Promise.resolve();
  });

  it('is done from the search, in an order that can be changed', async () => {
    found();
    api.routeIllRequest.mockResolvedValue({
      lenders: [lender(OAK, { preferred: true }), lender(PINE, { closed_until: '2026-12-28' })],
      left_out: [lender({ library_id: 'l4', name: 'Elm Library', code: 'ELM' }, { why: 'blocked' })],
    });
    api.placeIllRequest.mockRejectedValueOnce(new ApiError('Not just now', 500)).mockResolvedValue(request());
    const { container } = renderAt('/search?q=emma');
    fireEvent.click(await screen.findByRole('button', { name: 'Request' }));
    const list = await screen.findByRole('group', { name: 'Libraries to ask, in this order' });
    expect(list).toHaveTextContent(/Oak Library.*Preferred.*Pine Library.*Closed until Dec 28, 2026/);
    expect(screen.getByText('Not asked: Elm Library (on the list not to ask).')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    click('Ask Pine Library sooner');
    expect(within(list).getByRole('status')).toHaveTextContent('Pine Library is now 1 of 2');
    click('Ask Pine Library sooner');
    click('Place the request');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    click('Place the request');
    const link = await screen.findByRole('link', { name: 'See request 12' });
    expect(link).toHaveAttribute('href', '/organizations/org/library/ill/requests/r1');
    expect(api.placeIllRequest).toHaveBeenLastCalledWith('org', expect.objectContaining({
      borrower_id: 'l1', title: 'Emma: a novel', keep_order: true,
      lenders: [expect.objectContaining({ library_id: 'l3' }), expect.objectContaining({ library_id: 'l2' })],
    }));
    expect(screen.queryByRole('button', { name: 'Request' })).not.toBeInTheDocument();
  });

  it('keeps to the order worked out when nobody changes it', async () => {
    found();
    api.routeIllRequest.mockResolvedValue({ lenders: [], left_out: [] });
    api.placeIllRequest.mockResolvedValue(request());
    renderAt('/search?q=emma');
    fireEvent.click(await screen.findByRole('button', { name: 'Request' }));
    expect(await screen.findByText(/No library that has it can be asked now/)).toBeInTheDocument();
    click('Cancel');
    click('Request');
    click('Place the request');
    await waitFor(() => expect(api.placeIllRequest).toHaveBeenCalledWith('org', expect.objectContaining({ keep_order: false })));
  });

  it('can add the libraries found to a request already made', async () => {
    found();
    api.doToIllRequest.mockRejectedValueOnce(new ApiError('It has changed', 409)).mockResolvedValue(request());
    renderAt('/search?q=emma&request=r1');
    expect(await screen.findByRole('link', { name: 'request 12, Emma' })).toBeInTheDocument();
    click('Ask these libraries');
    expect(await screen.findByRole('alert')).toHaveTextContent('It has changed');
    click('Ask these libraries');
    await waitFor(() => expect(where()).toBe('/organizations/org/library/ill/requests/r1'));
    expect(api.doToIllRequest).toHaveBeenLastCalledWith('org', expect.anything(), 'lenders',
      { lenders: [expect.objectContaining({ library_id: 'l2' }), expect.objectContaining({ library_id: 'l3' })] });
  });

  it('is done by someone for one of several libraries, typing it in', async () => {
    ill.getIllMe.mockResolvedValue({ everything: true, libraries: [] });
    api.placeIllRequest.mockResolvedValue(request());
    const { container } = renderAt('/requests/new');
    await screen.findByLabelText('For which library');
    expect((await checkA11y(container)).violations).toEqual([]);
    click('Place the request');
    expect(screen.getByRole('alert')).toHaveTextContent('Give the title');
    type('Title', 'Emma');
    type('Year', '99');
    click('Place the request');
    expect(screen.getByRole('alert')).toHaveTextContent('four digits');
    type('Year', '1999');
    type('For which library', 'l2');
    type('Add a library', 'l3');
    click('Add');
    type('Needed by', '2027-03-01');
    click('Place the request');
    await waitFor(() => expect(where()).toBe('/organizations/org/library/ill/requests/r1'));
    expect(api.placeIllRequest).toHaveBeenCalledWith('org', expect.objectContaining({
      borrower_id: 'l2', title: 'Emma', year: 1999, author: null, isbns: [], needed_by: '2027-03-01', keep_order: true,
      lenders: [expect.objectContaining({ library_id: 'l3' })],
    }));
  });

  it('isn’t for someone no library that borrows has', async () => {
    ill.getIllLibraries.mockResolvedValue({ items: [entry(MAPLE, { borrows: false }), entry(OAK)], closures: [] });
    renderAt('/requests/new');
    expect(await screen.findByText(/You aren’t on the staff of a library that borrows/)).toBeInTheDocument();
    click('Close');
    await waitFor(() => expect(where()).toBe('/organizations/org/library/ill/requests'));
  });

  it('isn’t for someone who only looks', () => {
    grant('ill.view');
    renderAt('/requests/new');
    expect(screen.getByText(/lets you see requests, but not make them/)).toBeInTheDocument();
  });
});

describe('whom a library borrows from', () => {
  it('is chosen', async () => {
    api.getIllPreferences.mockResolvedValue({ preferred: [OAK], blocked: [], may_edit: true });
    api.setIllPreferences.mockRejectedValueOnce(new ApiError('Not just now', 500))
      .mockResolvedValue({ preferred: [], blocked: [PINE], may_edit: true });
    const { container } = renderAt('/libraries/l1');
    fireEvent.click(await screen.findByRole('button', { name: 'Change whom it borrows from' }));
    expect((await checkA11y(container)).violations).toEqual([]);
    click('Take out Oak Library');
    const never = screen.getByRole('group', { name: 'Never asked' });
    await within(never).findByRole('option', { name: 'Pine Library' });
    type('Add a library not to ask', 'l3');
    click('Add', within(never));
    // One already on a list can't be put on the other.
    expect(within(screen.getByRole('group', { name: /Asked first/ })).queryByRole('option', { name: 'Pine Library' })).not.toBeInTheDocument();
    click('Save');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    click('Save');
    await waitFor(() => expect(screen.getByRole('region', { name: 'Whom it borrows from' })).toHaveTextContent('Asked firstNoneNever askedPine Library'));
    expect(api.setIllPreferences).toHaveBeenLastCalledWith('org', 'l1', [], ['l3']);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Change whom it borrows from' })).toHaveFocus());
  });

  it('is its own business', async () => {
    api.getIllPreferences.mockRejectedValue(new ApiError('Not yours', 403));
    renderAt('/libraries/l2');
    await screen.findByRole('heading', { name: 'Oak Library', level: 1 });
    expect(screen.queryByRole('region', { name: 'Whom it borrows from' })).not.toBeInTheDocument();
  });
});

describe('settings', () => {
  const SETTINGS = { respond_days: 3, outside_days: 10, loan_days: 28, renewal_days: 14, max_renewals: 1, max_lenders: 10, spread_requests: true, editions_apart: false, forget_patron_days: 30,
    reader_pages: false, reader_requests: 'review' as const, reader_limit: 10, reader_note: null, email_readers: true };
  const ADDRESS = 'https://example.org/borrow/group';
  beforeEach(() => { api.getIllSettings.mockResolvedValue({ ...SETTINGS, reader_address: ADDRESS }); });

  it('are changed', async () => {
    api.changeIllSettings.mockRejectedValueOnce(new ApiError('Not just now', 500)).mockImplementation((_o, s) => Promise.resolve({ ...SETTINGS, reader_address: ADDRESS, ...s }));
    const { container } = renderAt('/settings');
    await screen.findByRole('form', { name: 'Settings' });
    expect((await checkA11y(container)).violations).toEqual([]);
    type('Days to answer', '99');
    click('Save');
    expect(screen.getByRole('alert')).toHaveTextContent('Days to answer: give a number from 1 to 30.');
    type('Days to answer', '4');
    fireEvent.click(screen.getByLabelText('Spread requests evenly'));
    fireEvent.click(screen.getByLabelText('Show each edition by itself'));
    click('Save');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    click('Save');
    await act(async () => {});
    await waitFor(() => expect(screen.getByText('Saved')).toBeInTheDocument());
    expect(api.changeIllSettings).toHaveBeenLastCalledWith('org', { ...SETTINGS, respond_days: 4, spread_requests: false, editions_apart: true });
  });

  it('say whether readers have pages, and what they can do there', async () => {
    api.changeIllSettings.mockImplementation((_o, s) => Promise.resolve({ ...SETTINGS, reader_address: ADDRESS, ...s }));
    const { container } = renderAt('/settings');
    fireEvent.click(await screen.findByLabelText('Pages for readers'));
    expect(screen.queryByRole('link', { name: /borrow\/group/ })).not.toBeInTheDocument();
    type('May readers ask for things themselves?', 'direct');
    type('What to tell readers', ' It’s free. ');
    fireEvent.click(screen.getByLabelText('Email readers'));
    type('Things a reader can ask for at once', '3');
    click('Save');
    expect(await screen.findByRole('link', { name: /borrow\/group/ })).toHaveAttribute('href', ADDRESS);
    expect(api.changeIllSettings).toHaveBeenLastCalledWith('org', {
      ...SETTINGS, reader_pages: true, reader_requests: 'direct', reader_note: 'It’s free.', email_readers: false, reader_limit: 3,
    });
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('are only seen by others', async () => {
    grant('ill.view');
    renderAt('/settings');
    expect(await screen.findByLabelText('Days to answer')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
  });
});

describe('a library outside the group', () => {
  const FAR = { library_id: 'l9', name: 'Far University', code: 'FAR' };
  const outside = (extra: Partial<IllOutside> = {}): IllOutside => ({
    side: 'lender', library: 'Far University', how: null, system: null, number: null, status: null, link: null, unsent: [], ...extra,
  });
  const asking = (o: Partial<IllOutside> = {}, extra: Partial<IllRequest> = {}) =>
    request({ lender: FAR, may: ['pass_on', 'lenders', 'cancel', 'message', 'will_send', 'cannot', 'ship'], outside: outside(o), ...extra });

  it('is asked by hand, and what it says is said for it', async () => {
    api.getIllRequest.mockResolvedValue(asking());
    api.doToIllRequest.mockResolvedValueOnce(asking({ status: 'passed_on', number: 'W-7' }))
      .mockResolvedValueOnce(asking({}, { status: 'unfilled', lender: null, outside: null, may: ['lenders', 'cancel'] }));
    const { container } = renderAt('/requests/r1');
    const panel = await screen.findByRole('region', { name: 'Far University is outside the group' });
    expect(panel).toHaveTextContent('Ask it in the way you usually would');
    expect(screen.getByText('When you hear from Far University')).toBeInTheDocument();
    // It would hear nothing of a message.
    expect(screen.queryByRole('form', { name: 'New message' })).not.toBeInTheDocument();
    click('We’ve asked them');
    type('Its number there (optional)', ' W-7 ');
    expect((await checkA11y(container)).violations).toEqual([]);
    click('Save');
    await waitFor(() => expect(panel).toHaveTextContent('How it is thereAskedIts number thereW-7'));
    expect(api.doToIllRequest).toHaveBeenLastCalledWith('org', expect.anything(), 'pass_on', { outside_id: 'W-7' });
    expect(screen.getByRole('button', { name: 'Give its number there' })).toBeInTheDocument();
    click('They can’t');
    expect(screen.getByRole('option', { name: 'Doesn’t lend it' })).toBeInTheDocument();
    type('What they said (optional)', 'Sorry');
    fireEvent.click(within(screen.getByRole('form', { name: 'They can’t' })).getByRole('button', { name: 'They can’t' }));
    await waitFor(() => expect(api.doToIllRequest).toHaveBeenLastCalledWith('org', expect.anything(), 'cannot', { note: 'Sorry', reason: 'not_on_shelf' }));
  });

  it('is asked on its form', async () => {
    api.getIllRequest.mockResolvedValue(asking({ how: 'openurl', system: 'WorldShare', link: 'https://example.org/?rft.btitle=Emma' }));
    renderAt('/requests/r1');
    expect(await screen.findByRole('link', { name: /^Open the form at WorldShare/ }))
      .toHaveAttribute('href', 'https://example.org/?rft.btitle=Emma');
    expect(screen.getByText('Ask for it on the form below, then say here that you have.')).toBeInTheDocument();
  });

  it('hears through its system, or is told again', async () => {
    const unsent = [{ message_id: 'm1', what: 'asked', failed: true, why: 'It refused it' }, { message_id: 'm2', what: 'message', failed: false, why: 'It couldn’t be reached' }];
    api.getIllRequest.mockResolvedValue(asking({ how: 'iso18626', system: 'ReShare', unsent }));
    const { container } = renderAt('/requests/r1');
    const panel = await screen.findByRole('region', { name: 'Far University is outside the group' });
    expect(panel).toHaveTextContent('It’s asked through ReShare');
    expect(panel).toHaveTextContent('Far University couldn’t be told that you’d like it: it refused it.');
    expect(panel).toHaveTextContent('Far University hasn’t yet been told what you wrote: it couldn’t be reached. It’ll be tried again within the hour.');
    expect(screen.getByRole('form', { name: 'New message' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    api.tellIllSystem.mockRejectedValueOnce(new ApiError('That has been sent', 409))
      .mockResolvedValueOnce(asking({ how: 'iso18626', system: 'ReShare', unsent }))
      .mockResolvedValueOnce(asking({ how: 'iso18626', system: 'ReShare', unsent: [unsent[1]] }))
      .mockResolvedValueOnce(asking({ how: 'iso18626', system: 'ReShare' }));
    const again = () => fireEvent.click(within(panel).getAllByRole('button', { name: 'Try again now' })[0]);
    again();
    expect(await within(panel).findByRole('alert')).toHaveTextContent('That has been sent');
    again();
    expect(await screen.findByText('Far University still couldn’t be told')).toBeInTheDocument();
    again();
    expect(await screen.findByText('Far University has been told')).toBeInTheDocument();
    expect(api.tellIllSystem).toHaveBeenLastCalledWith('org', 'r1', 'm1', 'again');
    fireEvent.click(within(panel).getByRole('button', { name: 'We’ve told them' }));
    await waitFor(() => expect(within(panel).queryByRole('button')).not.toBeInTheDocument());
    expect(api.tellIllSystem).toHaveBeenLastCalledWith('org', 'r1', 'm2', 'drop');
  });

  it('only shows what is unsent to those who can’t do anything about it', async () => {
    grant('ill.view');
    api.getIllRequest.mockResolvedValue(asking({ how: 'illiad', system: 'ILLiad', unsent: [{ message_id: 'm1', what: 'asked', failed: true, why: null }] }));
    renderAt('/requests/r1');
    const panel = await screen.findByRole('region', { name: 'Far University is outside the group' });
    expect(panel).toHaveTextContent('Far University couldn’t be told that you’d like it.');
    expect(within(panel).queryByRole('button')).not.toBeInTheDocument();
  });

  it('borrows', async () => {
    api.getIllRequest.mockResolvedValue(request({
      status: 'sending', borrower: FAR, lender: MAPLE, sides: ['lender'], outside: outside({ side: 'borrower', how: 'iso18626', system: 'ReShare', number: 'X1' }),
      may: ['ship', 'cannot', 'message'],
    }));
    renderAt('/requests/r1');
    const panel = await screen.findByRole('region', { name: 'Far University is outside the group' });
    expect(panel).toHaveTextContent('It’s told what happens through ReShare.');
    expect(screen.getByRole('heading', { name: 'To send' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'We’ve sent it' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Who it’s for' })).not.toBeInTheDocument();
  });

  it('is looked after by whoever runs interlibrary loan, without being taken for theirs', async () => {
    api.getIllRequest.mockResolvedValue(request({
      status: 'received', borrower: FAR, lender: MAPLE, sides: ['borrower', 'lender'], outside: outside({ side: 'borrower' }),
      may: ['return', 'ask_renewal'],
    }));
    renderAt('/requests/r1');
    expect(await screen.findByRole('heading', { name: 'On loan' })).toBeInTheDocument();
    expect(screen.getByText('When you hear from Far University')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'They’ve sent it back' })).toBeInTheDocument();
    expect(screen.queryByText('Send it back to')).not.toBeInTheDocument();
  });

  it('has libraries chosen to ask, if it names none', async () => {
    const review = (attempts: IllAttempt[]) => request({
      status: 'review', borrower: FAR, lender: null, sides: ['borrower'], outside: outside({ side: 'borrower', how: 'iso18626', system: 'ReShare' }),
      may: ['approve', 'lenders', 'cancel'], attempts,
    });
    api.getIllRequest.mockResolvedValue(review([]));
    api.doToIllRequest.mockResolvedValueOnce(review([attempt(OAK)])).mockResolvedValueOnce(request());
    ill.getIllLibraries.mockResolvedValue({ items: [entry(FAR, { outside: true }), entry({ library_id: 'l8', name: 'Other University', code: 'O' }, { outside: true }), entry(OAK)], closures: [] });
    renderAt('/requests/r1');
    expect(await screen.findByRole('heading', { name: 'To approve' })).toBeInTheDocument();
    expect(screen.queryByText(/When you hear from/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Ask other libraries' })).not.toBeInTheDocument();
    click('Choose libraries to ask');
    await screen.findByRole('option', { name: 'Oak Library' });
    expect(screen.queryByRole('option', { name: /Other University/ })).not.toBeInTheDocument();
    type('Add a library', 'l2');
    click('Add');
    click('Save');
    fireEvent.click(await screen.findByRole('button', { name: 'Ask other libraries' }));
    await waitFor(() => expect(api.doToIllRequest).toHaveBeenLastCalledWith('org', expect.anything(), 'approve', {}));
  });

  it('can be added to the libraries to ask', async () => {
    ill.getIllMe.mockResolvedValue({ everything: true, libraries: [{ ...MAPLE, is_manager: true }] });
    ill.getIllLibraries.mockResolvedValue({ items: [entry(FAR, { outside: true }), entry(MAPLE), entry(OAK)], closures: [] });
    api.placeIllRequest.mockResolvedValue(request());
    renderAt('/requests/new');
    type('Title', 'Rare thing');
    await screen.findByLabelText('For which library');
    const choices = () => within(screen.getByLabelText('Add a library')).getAllByRole('option').map((o) => o.textContent);
    await waitFor(() => expect(choices()).toEqual(['Choose one', 'Oak Library', 'Far University (outside the group)']));
    type('Add a library', 'l9');
    click('Add');
    click('Place the request');
    await waitFor(() => expect(api.placeIllRequest).toHaveBeenCalledWith('org', expect.objectContaining({
      borrower_id: 'l1', keep_order: true, lenders: [expect.objectContaining({ library_id: 'l9' })],
    })));
  });

  it('isn’t asked for what another wants', async () => {
    const other = { library_id: 'l8', name: 'Other University', code: 'OTHER' };
    ill.getIllMe.mockResolvedValue({ everything: true, libraries: [{ ...MAPLE, is_manager: true }] });
    ill.getIllLibraries.mockResolvedValue({ items: [entry(FAR, { outside: true }), entry(other, { outside: true }), entry(MAPLE), entry(OAK)], closures: [] });
    renderAt('/requests/new');
    await waitFor(() => expect(screen.getByLabelText('For which library')).toBeInTheDocument());
    type('For which library', 'l9');
    expect(within(screen.getByLabelText('Add a library')).getAllByRole('option').map((o) => o.textContent))
      .toEqual(['Choose one', 'Maple Library', 'Oak Library']);
  });

  it('can be asked as well as those a search found', async () => {
    ill.getIllLibraries.mockResolvedValue({ items: [entry(MAPLE), entry(OAK), entry(FAR, { outside: true })], closures: [] });
    ill.searchIll.mockImplementation((_at, _q, hear) => {
      hear({ titles: [{
        key: 'k', title: 'Emma', subtitle: null, author: null, format: 'book', format_label: 'Book', year: null, first_year: null,
        edition: null, publisher: null, language: null, isbns: [], lccn: null, oclc: null, summary: null, subjects: [], libraries: 1,
        available_at: 1, holdings: [{ library_id: 'l2', library: 'Oak Library', code: 'OAK', connection_id: 'c', record_id: '1',
          call_number: null, location: null, copies: 1, available: 1, status: 'available', due: null, checked: true,
          as_of: null }],
      }], total: 1, searching: 0, more: false, done: true, catalogs: [{ connection_id: 'c', name: 'Oak', shared: false, state: 'found', found: 1, shown: 1, message: null }] });
      return Promise.resolve();
    });
    api.routeIllRequest.mockResolvedValue({ left_out: [], lenders: [
      { ...OAK, status: 'available', call_number: null, location: null, preferred: false, closed_until: null, why: null },
    ] });
    api.placeIllRequest.mockResolvedValue(request());
    renderAt('/search?q=emma');
    fireEvent.click(await screen.findByRole('button', { name: /^Request/ }));
    const add = await screen.findByLabelText('Add a library outside the group');
    expect(within(add).getAllByRole('option').map((o) => o.textContent)).toEqual(['Choose one', 'Far University (outside the group)']);
    fireEvent.change(add, { target: { value: 'l9' } });
    click('Add');
    click('Place the request');
    await waitFor(() => expect(api.placeIllRequest).toHaveBeenCalledWith('org', expect.objectContaining({
      keep_order: true, lenders: [expect.objectContaining({ library_id: 'l2' }), expect.objectContaining({ library_id: 'l9' })],
    })));
  });
});
