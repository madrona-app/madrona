import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import IllPrintPage from '../../pages/bridge/ill/IllPrintPage';
import IllReportsPage from '../../pages/bridge/ill/IllReportsPage';
import IllScanPage from '../../pages/bridge/ill/IllScanPage';
import * as illApi from '../../lib/api/ill';
import * as requestsApi from '../../lib/api/illRequests';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { saveFile } from '../../lib/saveFile';
import { ApiError } from '../../lib/apiClient';
import { todayHere } from '../../components/bridge/illForWhom';
import { checkA11y } from '../a11y';
import type { IllLibrary } from '../../lib/api/ill';
import type { IllReport, IllRequest, IllRequestRow } from '../../lib/api/illRequests';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/saveFile', () => ({ saveFile: vi.fn() }));
vi.mock('../../lib/api/ill', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/ill')>()), getIllMe: vi.fn(), getIllLibraries: vi.fn(),
}));
vi.mock('../../lib/api/illRequests', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/illRequests')>()),
  getIllRequests: vi.fn(), doToIllRequest: vi.fn(), getIllSheets: vi.fn(), printIll: vi.fn(), getIllReports: vi.fn(),
  getIllReport: vi.fn(), getIllReportFile: vi.fn(),
}));

const ill = vi.mocked(illApi);
const api = vi.mocked(requestsApi);
const MAPLE = { library_id: 'l1', name: 'Maple Library', code: 'MAPLE' };
const OAK = { library_id: 'l2', name: 'Oak Library', code: 'OAK' };
const row = (number: number, extra: Partial<IllRequest> = {}) => ({
  request_id: `r${number}`, number, status: 'asking', title: `Book ${number}`, borrower: MAPLE, lender: OAK, location: null,
  call_number: 'FIC A', due_on: null, patron_name: null, patron_phone: null, patron_email: null, ...extra,
}) as unknown as IllRequest;

function Where() {
  const { search } = useLocation();
  return <output data-testid="where">{search}</output>;
}
function show(page: React.ReactElement, search = '') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/organizations/org${search}`]}>
        <Routes><Route path="/organizations/:orgId" element={page} /></Routes>
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(usePermissionsHook.usePermissions).mockReturnValue({ hasPermission: () => true } as never);
  ill.getIllMe.mockResolvedValue({ everything: true, libraries: [] });
  ill.getIllLibraries.mockResolvedValue({ closures: [], items: [MAPLE, OAK].map((l) => ({ ...l, is_active: true, lends: true, borrows: true }) as IllLibrary) });
});

describe('printing', () => {
  const PDF = new Blob(['%PDF']);
  beforeEach(() => {
    api.getIllRequests.mockImplementation((_o, q) => Promise.resolve(q.side === 'lending'
      ? { items: [row(1), row(2), row(3, { lender: null })], total: 3 } : { items: [row(4, { status: 'received' })], total: 1 }));
    api.printIll.mockResolvedValue(PDF);
    api.getIllSheets.mockResolvedValue({ items: [{ key: 'a', name: 'Ten a sheet', per_sheet: 10 }, { key: 'b', name: 'Six a sheet', per_sheet: 6 }] });
  });

  it('prints the list of what to find, of those chosen', async () => {
    const { container } = show(<IllPrintPage />);
    expect(await screen.findByRole('group', { name: 'To find and send (2 of 2 chosen)' })).toBeInTheDocument();
    expect(api.getIllRequests).toHaveBeenCalledWith('org', { side: 'lending', status: ['asking', 'sending'], library: '', limit: 200 });
    expect((await checkA11y(container)).violations).toEqual([]);
    click('Choose none');
    click('Make the PDF');
    expect(screen.getByRole('alert')).toHaveTextContent('Choose at least one');
    click('Choose all');
    fireEvent.click(screen.getByLabelText(/Book 1/));
    click('Make the PDF');
    await waitFor(() => expect(saveFile).toHaveBeenCalledWith(PDF, `interlibrary-loan-list-${todayHere()}.pdf`));
    expect(api.printIll).toHaveBeenCalledWith('org', { kind: 'list', requests: ['r2'], paper: 'letter' });
    expect(await screen.findByText(/The PDF has been downloaded/)).toBeInTheDocument();
  });

  it('prints straps, naming readers if asked to', async () => {
    show(<IllPrintPage />);
    type('What to print', 'straps');
    expect(screen.queryByLabelText('Say which reader each is for')).not.toBeInTheDocument();
    type('Of which requests', 'back');
    await screen.findByLabelText(/Book 4/);
    fireEvent.click(screen.getByLabelText('Say which reader each is for'));
    type('Paper', 'a4');
    click('Make the PDF');
    await waitFor(() => expect(api.printIll).toHaveBeenCalledWith('org', { kind: 'straps', requests: ['r4'], paper: 'a4', reader: true }));
  });

  it('prints labels, from part way down a sheet', async () => {
    api.printIll.mockRejectedValueOnce(new ApiError('Start again', 422));
    show(<IllPrintPage />);
    await screen.findByLabelText(/Book 1/);
    type('What to print', 'labels');
    await screen.findByRole('option', { name: 'Six a sheet' });
    type('Sheet of labels', 'b');
    type('First label to print on', '7');
    click('Make the PDF');
    expect(screen.getByRole('alert')).toHaveTextContent('from 1 to 6');
    type('First label to print on', '3');
    click('Make the PDF');
    expect(await screen.findByRole('alert')).toHaveTextContent('Start again');
    click('Make the PDF');
    await waitFor(() => expect(saveFile).toHaveBeenCalled());
    expect(api.printIll).toHaveBeenLastCalledWith('org', { kind: 'labels', requests: ['r1', 'r2'], sheet: 'b', start_at: 3 });
  });

  it('is of one library, and says when there is nothing', async () => {
    show(<IllPrintPage />);
    fireEvent.change(await screen.findByLabelText('Library'), { target: { value: 'l2' } });
    expect(screen.getByTestId('where')).toHaveTextContent('?library=l2');
    await waitFor(() => expect(api.getIllRequests).toHaveBeenLastCalledWith('org', expect.objectContaining({ library: 'l2' })));
    api.getIllRequests.mockResolvedValue({ items: [], total: 0 });
    type('Library', 'l1');
    expect(await screen.findByText('None.')).toBeInTheDocument();
  });
});

describe('scanning', () => {
  const found = (...items: IllRequestRow[]) => api.getIllRequests.mockResolvedValue({ items, total: items.length });
  const scan = (text: string) => {
    type('Number on the strap, or its barcode', text);
    click('Enter');
  };

  it('notes what arrives, and undoes it', async () => {
    found(row(12, { status: 'shipped' }), row(112));
    api.doToIllRequest.mockResolvedValueOnce(row(12, { status: 'received', due_on: '2027-01-05', patron_name: 'Ann Reader', patron_phone: '555 0100' }));
    const { container } = show(<IllScanPage />);
    scan(' ILL12 ');
    expect(screen.getByLabelText('Number on the strap, or its barcode')).toHaveValue('');
    expect(screen.getByLabelText('Number on the strap, or its barcode')).toHaveFocus();
    expect(await screen.findByText('Arrived, due back Jan 5, 2027. For Ann Reader, 555 0100.')).toBeInTheDocument();
    expect(api.getIllRequests).toHaveBeenCalledWith('org', expect.objectContaining({ side: 'borrowing', q: '12', show: 'all' }));
    expect(api.doToIllRequest).toHaveBeenCalledWith('org', expect.objectContaining({ request_id: 'r12', status: 'shipped' }), 'receive');
    expect(screen.getByText(/^Book 12: Arrived/, { selector: '[role=status]' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    api.doToIllRequest.mockResolvedValueOnce(row(12));
    click('Undo Book 12');
    expect(await screen.findByText('Undone.')).toBeInTheDocument();
    expect(api.doToIllRequest).toHaveBeenLastCalledWith('org', expect.objectContaining({ status: 'received' }), 'undo');
    expect(screen.queryByRole('button', { name: 'Undo Book 12' })).not.toBeInTheDocument();
  });

  it.each([
    ['return', 'borrowing', 'Going back to Oak Library.'],
    ['ship', 'lending', 'Going to Maple Library, due back Jan 5, 2027.'],
    ['complete', 'lending', 'Back, and finished.'],
  ])('notes what is done to %s', async (doing, side, words) => {
    found(row(12));
    api.doToIllRequest.mockResolvedValue(row(12, { due_on: '2027-01-05' }));
    show(<IllScanPage />);
    type('What’s happening', doing);
    scan('12');
    expect(await screen.findByText(words)).toBeInTheDocument();
    expect(api.getIllRequests).toHaveBeenCalledWith('org', expect.objectContaining({ side }));
  });

  it('finds a thing by its own barcode, if only one it could be is out', async () => {
    found(row(1, { status: 'done' }), row(2));
    api.doToIllRequest.mockResolvedValue(row(2));
    show(<IllScanPage />);
    scan('30000012345678');
    await waitFor(() => expect(api.doToIllRequest).toHaveBeenCalledWith('org', expect.objectContaining({ request_id: 'r2' }), 'receive'));
    found(row(1), row(2));
    scan('30000012345678');
    expect(await screen.findByText(/More than one request fits/, { selector: 'li p' })).toBeInTheDocument();
  });

  it('says why when it can’t', async () => {
    found();
    show(<IllScanPage />);
    scan('  ');
    expect(api.getIllRequests).not.toHaveBeenCalled();
    scan('99');
    expect(await screen.findByText('You aren’t borrowing anything with that number.')).toBeInTheDocument();
    found(row(12));
    api.doToIllRequest.mockRejectedValue(new ApiError('This request has moved on: it is borrowed', 409));
    scan('12');
    expect(await screen.findByText(/it is borrowed/, { selector: 'li p' })).toBeInTheDocument();
  });

  it('isn’t for those who only look', () => {
    vi.mocked(usePermissionsHook.usePermissions).mockReturnValue({ hasPermission: () => false } as never);
    show(<IllScanPage />);
    expect(screen.getByText(/lets you see requests/)).toBeInTheDocument();
  });
});

describe('reports', () => {
  const REPORT: IllReport = {
    key: 'libraries', title: 'By library', about: 'How much.', period: true, start: '2026-01-01', end: '2026-12-08', count: 1200,
    columns: [
      { key: 'library', label: 'Library', kind: 'text' }, { key: 'number', label: 'Number', kind: 'number' },
      { key: 'lent', label: 'Lent', kind: 'number' }, { key: 'filled', label: 'Filled', kind: 'percent' },
      { key: 'days', label: 'Days', kind: 'days' }, { key: 'due', label: 'Due', kind: 'date' }, { key: 'month', label: 'Month', kind: 'text' },
    ],
    rows: [{ library: 'Maple', number: 1234, lent: 1234, filled: 50, days: 1.5, due: '2026-12-01', month: '2026-12' },
      { library: 'Oak', number: 1, lent: 0, filled: null, days: null, due: null, month: null }],
    totals: { library: 'Together', number: null, lent: 1234, filled: 50, days: 1.5, due: null, month: 'All' },
  };
  beforeEach(() => {
    api.getIllReports.mockResolvedValue({ items: [
      { key: 'libraries', title: 'By library', about: '', period: true }, { key: 'overdue', title: 'Overdue now', about: '', period: false },
    ] });
    api.getIllReport.mockImplementation((_o, key) => Promise.resolve(key === 'overdue' ? { ...REPORT, key, title: 'Overdue now', period: false, rows: [], count: 0, totals: null } : REPORT));
    api.getIllReportFile.mockResolvedValue(new Blob(['a,b']));
  });

  it('show what they say', async () => {
    const { container } = show(<IllReportsPage />);
    const table = await screen.findByRole('table', { name: 'By library' });
    const rows = within(table).getAllByRole('row').map((r) => [...r.children].map((c) => c.textContent));
    expect(rows).toEqual([
      ['Library', 'Number', 'Lent', 'Filled', 'Days', 'Due', 'Month'],
      ['Maple', '1234', '1,234', '50%', '1.5', 'Dec 1, 2026', expect.stringMatching(/Dec.* 2026/)],
      ['Oak', '1', '0', '—', '—', '—', '—'],
      ['Together', '—', '1,234', '50%', '1.5', '—', 'All'],
    ]);
    expect(screen.getByText(/The first 2 of 1,200/)).toBeInTheDocument();
    expect(api.getIllReport).toHaveBeenCalledWith('org', 'libraries', { start: `${todayHere().slice(0, 4)}-01-01`, end: todayHere(), library: '' });
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('are of the days and library chosen', async () => {
    show(<IllReportsPage />);
    await screen.findByRole('table');
    type('From', '2026-12-01');
    type('To', '2026-11-01');
    click('Show');
    expect(screen.getByRole('alert')).toHaveTextContent('before the first');
    type('To', '');
    click('Show');
    expect(screen.getByRole('alert')).toHaveTextContent('Give the first day');
    type('To', '2026-12-31');
    click('Show');
    await waitFor(() => expect(api.getIllReport).toHaveBeenLastCalledWith('org', 'libraries', { start: '2026-12-01', end: '2026-12-31', library: '' }));
    type('Library', 'l2');
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('library=l2'));
    type('Report', 'overdue');
    expect(await screen.findByText('Nothing to report.')).toBeInTheDocument();
    // That one is as things are now.
    expect(screen.queryByLabelText('From')).not.toBeInTheDocument();
  });

  it('are downloaded', async () => {
    api.getIllReportFile.mockRejectedValueOnce(new ApiError('Not just now', 500));
    show(<IllReportsPage />, '?report=libraries&start=2026-12-01&end=2026-12-31');
    await screen.findByRole('table');
    click('Download as a spreadsheet');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    click('Download as a spreadsheet');
    await waitFor(() => expect(saveFile).toHaveBeenCalledWith(expect.any(Blob), 'interlibrary-loan-libraries-2026-12-01-to-2026-12-31.csv'));
    expect(await screen.findByText('Downloaded.')).toBeInTheDocument();
  });

  it('say when they can’t be had', async () => {
    api.getIllReport.mockRejectedValue(new ApiError('There’s no such report', 404));
    show(<IllReportsPage />, '?report=nonsense');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});
