import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within, act } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import IllLibraryPage from '../../pages/bridge/ill/IllLibraryPage';
import IllNewRequestPage from '../../pages/bridge/ill/IllNewRequestPage';
import IllRequestPage from '../../pages/bridge/ill/IllRequestPage';
import IllRequestsPage from '../../pages/bridge/ill/IllRequestsPage';
import IllSearchPage from '../../pages/bridge/ill/IllSearchPage';
import IllSettingsPage from '../../pages/bridge/ill/IllSettingsPage';
import * as illApi from '../../lib/api/ill';
import * as requestsApi from '../../lib/api/illRequests';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { ApiError } from '../../lib/apiClient';
import { saveFile } from '../../lib/saveFile';
import { checkA11y } from '../a11y';
import type { IllLibrary, IllTitle } from '../../lib/api/ill';
import type { IllAttempt, IllRequest, IllRequestRow, IllRouteLender } from '../../lib/api/illRequests';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/ill', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/ill')>()),
  searchIll: vi.fn(), getIllMe: vi.fn(), getIllLibraries: vi.fn(), getIllLibrary: vi.fn(), getIllConnections: vi.fn(),
}));
vi.mock('../../lib/api/illRequests', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/illRequests')>()),
  getIllRequests: vi.fn(), getIllCounts: vi.fn(), getIllRequest: vi.fn(), placeIllRequest: vi.fn(), changeIllRequest: vi.fn(),
  doToIllRequest: vi.fn(), readIllMessages: vi.fn(), routeIllRequest: vi.fn(), getIllPreferences: vi.fn(),
  setIllPreferences: vi.fn(), getIllSettings: vi.fn(), changeIllSettings: vi.fn(), printIll: vi.fn(),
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
  year: 1999, borrower: MAPLE, lender: OAK, patron_name: 'Ann Reader', placed_by: 'staff', needed_by: '2027-01-15',
  respond_by: '2026-12-14', due_on: null, overdue: false, call_number: 'FIC AUS', location: 'Upstairs', renewal: null,
  unread: false, sides: ['borrower'], created_at: '2026-12-08T09:00:00Z', updated_at: '2026-12-08T09:00:00Z',
  publisher: null, edition: null, isbns: ['9780000000001'], oclc: null, lccn: null, note: 'Any edition', item_barcode: null,
  renewals: 0, collected_at: null, shipped_at: null, received_at: null, returned_at: null, closed_at: null,
  patron_barcode: '29', patron_email: 'ann@example.org', patron_phone: null, staff_note: null, reader_checked: false,
  attempts: [attempt(OAK, { status: 'asked', asked_at: '2026-12-08T09:00:00Z' }), attempt(PINE)],
  events: [{ at: '2026-12-08T09:00:00Z', what: 'placed', library: null, who: 'Jo', detail: {} }],
  messages: [], usual_due_on: '2027-01-05', may: ['lenders', 'receive', 'cancel', 'message'], ...extra,
});

function Where() {
  const { pathname, search } = useLocation();
  return <output data-testid="where">{pathname + search}</output>;
}
const where = () => screen.getByTestId('where').textContent;

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const base = '/organizations/:orgId/bridge/ill';
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/organizations/org/bridge/ill${path}`]}>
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
      row(), row({ request_id: 'r2', number: 13, title: 'Persuasion', status: 'received', due_on: '2026-12-01', overdue: true, renewal: 'asked', unread: true }),
    ] });
    const { container } = renderAt('/requests');
    const table = await screen.findByRole('table', { name: 'Requests to borrow' });
    const [, emma, persuasion] = within(table).getAllByRole('row');
    expect(emma).toHaveTextContent('Being asked foranswer by Dec 14, 2026needed by Jan 15, 2027Oak LibraryAnn Reader');
    expect(persuasion).toHaveTextContent('Hereoverdue: was due Dec 1, 2026more time asked forNew message');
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
    await waitFor(() => expect(where()).toBe('/organizations/org/bridge/ill/requests/r1'));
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
    expect(screen.getByRole('region', { name: 'Being asked for' })).toHaveTextContent(
      'Maple Library would like it from Oak Library, which has until Dec 14, 2026 to answer.');
    expect(screen.getByRole('region', { name: 'Who it’s for' })).toHaveTextContent('Ann Reader');
    const asked = within(screen.getByRole('table', { name: 'Libraries asked' })).getAllByRole('row').map((r) => r.textContent);
    expect(asked[1]).toContain('Oak LibraryBeing asked');
    expect(asked[2]).toContain('Pine LibraryTo be asked');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('is answered by the library asked, and sent', async () => {
    const asked = request({ sides: ['lender'], may: ['will_send', 'ship', 'cannot', 'message'], attempts: [], patron_name: null });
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
    expect(screen.getByRole('group', { name: 'What you can do' })).toHaveFocus();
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
    expect(await screen.findByRole('region', { name: 'Being asked for' })).toBeInTheDocument();
  });

  it('is asked of other libraries', async () => {
    api.doToIllRequest.mockResolvedValue(request());
    renderAt('/requests/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'Choose libraries to ask' }));
    const list = screen.getByRole('group', { name: 'Libraries still to ask, in this order' });
    expect(list).toHaveTextContent('Pine Library');
    expect(screen.getByRole('link', { name: 'search for who has it' })).toHaveAttribute('href', '/organizations/org/bridge/ill/search?title=Emma&request=r1');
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
    expect(screen.getByRole('button', { name: 'Change' })).toHaveFocus();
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
    expect(await screen.findByRole('region', { name: 'Being asked for' })).toBeInTheDocument();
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
    onResults({ titles: [EMMA], total: 1, searching: 0, done: true, catalogs: [{ connection_id: 'c', name: 'Oak', state: 'found', found: 1, shown: 1, message: null }] });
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
    expect(link).toHaveAttribute('href', '/organizations/org/bridge/ill/requests/r1');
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
    await waitFor(() => expect(where()).toBe('/organizations/org/bridge/ill/requests/r1'));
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
    await waitFor(() => expect(where()).toBe('/organizations/org/bridge/ill/requests/r1'));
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
    await waitFor(() => expect(where()).toBe('/organizations/org/bridge/ill/requests'));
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
    expect(screen.getByRole('button', { name: 'Change whom it borrows from' })).toHaveFocus();
  });

  it('is its own business', async () => {
    api.getIllPreferences.mockRejectedValue(new ApiError('Not yours', 403));
    renderAt('/libraries/l2');
    await screen.findByRole('heading', { name: 'Oak Library', level: 1 });
    expect(screen.queryByRole('region', { name: 'Whom it borrows from' })).not.toBeInTheDocument();
  });
});

describe('settings', () => {
  const SETTINGS = { respond_days: 3, loan_days: 28, renewal_days: 14, max_renewals: 1, max_lenders: 10, spread_requests: true, forget_patron_days: 30,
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
    fireEvent.click(screen.getByLabelText('Share the work out'));
    click('Save');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    click('Save');
    await act(async () => {});
    await waitFor(() => expect(screen.getByText('Saved')).toBeInTheDocument());
    expect(api.changeIllSettings).toHaveBeenLastCalledWith('org', { ...SETTINGS, respond_days: 4, spread_requests: false });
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
