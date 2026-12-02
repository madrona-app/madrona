import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryRecordsPage from '../../pages/library/LibraryRecordsPage';
import LibraryRecordPage from '../../pages/library/LibraryRecordWorkspacePage';
import * as libraryApi from '../../lib/api/library';
import * as reportsApi from '../../lib/api/reports';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { BibRecord } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
// The record page is a workspace: it tells the Guide and the page context what it shows.
vi.mock('../../contexts/AgentChatContext', () => ({
  useAgentChatContext: () => ({
    setEntityContext: vi.fn(), isOpen: false, entityContext: null, openChat: vi.fn(),
    closeChat: vi.fn(), openChatWithMessage: vi.fn(), registerDispatch: vi.fn(),
  }),
}));
vi.mock('../../contexts/PageContext', () => ({
  usePageContext: () => ({ setPageContext: vi.fn(), clearEntityContext: vi.fn(), hasProvider: true }),
}));
vi.mock('../../contexts/ToastContext', () => ({
  useToast: () => ({ showToast: vi.fn(), toasts: [], dismissToast: vi.fn() }),
}));
vi.mock('../../hooks/useAuth', () => ({ useAuth: () => ({ hasAppAccess: () => true }) }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getBibRecords: vi.fn(),
    getBibRecord: vi.fn(),
    createBibRecord: vi.fn(),
    updateBibRecord: vi.fn(),
    deleteBibRecord: vi.fn(),
    addBibHolding: vi.fn(),
    updateBibHolding: vi.fn(),
    deleteBibHolding: vi.fn(),
    addBibItem: vi.fn(),
    updateBibItem: vi.fn(),
    deleteBibItem: vi.fn(),
    addBibSubject: vi.fn(),
    removeBibSubject: vi.fn(),
    addBibName: vi.fn(),
    removeBibName: vi.fn(),
    getShelvingLocations: vi.fn(),
    getLibraryTypes: vi.fn(),
    getLibraryNames: vi.fn(),
    getLibrarySubjects: vi.fn(),
    createLibraryName: vi.fn(),
    createLibrarySubject: vi.fn(),
    listBibMedia: vi.fn(),
    linkBibMedia: vi.fn(),
    unlinkBibMedia: vi.fn(),
    setPrimaryBibMedia: vi.fn(),
    updateBibMedia: vi.fn(),
  };
});
vi.mock('../../lib/api/reports', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/reports')>();
  return { ...actual, getRecordAuditHistory: vi.fn() };
});

const lib = vi.mocked(libraryApi);
const reports = vi.mocked(reportsApi);
const perms = vi.mocked(usePermissionsHook.usePermissions);

function grant(keys: string[] | 'all') {
  perms.mockReturnValue({
    hasPermission: vi.fn((k: string) => keys === 'all' || keys.includes(k)),
    hasAnyPermission: vi.fn().mockReturnValue(true),
    hasAllPermissions: vi.fn().mockReturnValue(true),
  } as never);
}

/** A copy where its holding is (Stacks, TB HV1593). */
const WITH_HOLDING = {
  location_id: null, location_name: null, location_code: null,
  temporary_location_id: null, temporary_location_name: null, temporary_location_code: null,
  call_number: null,
  effective_location_id: 'loc1', effective_location_name: 'Stacks', effective_location_code: 'ST',
  effective_call_number: 'TB HV1593',
  material_type_id: null, material_type_name: null, loan_type_id: null, loan_type_name: null,
  temporary_loan_type_id: null, temporary_loan_type_name: null,
  effective_loan_type_id: null, effective_loan_type_name: null,
};

const libType = (id: string, name: string, extra: Partial<libraryApi.LibraryType> = {}): libraryApi.LibraryType => ({
  id, name, code: null, description: null, is_active: true, sort_order: 0, item_count: 0,
  created_at: null, updated_at: null, ...extra,
});
const MATERIALS = [libType('mt1', 'Braille volume', { code: 'BR' }), libType('mt2', 'Audio CD')];
const LOANS = [libType('lt1', 'Standard loan'), libType('lt2', 'Reading room only')];

const NO_FLAGS = {
  ...WITH_HOLDING,
  status_changed_at: null,
  withdrawn: false, withdrawn_on: null, withdrawn_reason: null,
  damaged: false, damaged_on: null, damaged_reason: null,
  not_for_loan: false, not_for_loan_on: null, not_for_loan_reason: null,
  restricted: false, restricted_on: null, restricted_reason: null,
};

const RECORD: BibRecord = {
  bib_record_id: 'r1',
  organization_id: 'org-1',
  record_type: 'braille',
  title: 'Walking Alone and Marching Together',
  subtitle: 'A history of the organized blind movement',
  statement_of_responsibility: 'Floyd Matson',
  edition: null,
  place: 'Baltimore',
  publisher: 'National Federation of the Blind',
  date_display: '1990',
  date_earliest: 1990,
  date_latest: 1990,
  extent: '12 volumes of braille',
  series_statement: null,
  language: 'English',
  isbn: null,
  issn: null,
  lccn: null,
  oclc_number: null,
  call_number: 'HV1593 .M38 1990',
  format_notes: null,
  notes: null,
  holding_count: 1,
  item_count: 2,
  holdings: [{
    holding_id: 'h1', bib_record_id: 'r1', location_id: 'loc1', location_name: 'Stacks', location_code: 'ST',
    call_number: 'TB HV1593', holdings_statement: 'v.1-12', shelving_notes: null,
    public_note: null, staff_note: null, created_at: null, updated_at: null,
    items: [
      { item_id: 'i1', holding_id: 'h1', barcode: 'T0001', copy_number: '1', enumeration: 'v.1', chronology: null,
        status: 'available', condition_note: null, media_count: 2,
        created_at: null, updated_at: null, ...NO_FLAGS,
        damaged: true, damaged_on: '2019-05-02', damaged_reason: 'Water' },
      { item_id: 'i2', holding_id: 'h1', barcode: 'T0002', copy_number: '1', enumeration: 'v.2', chronology: null,
        status: 'checked_out', condition_note: null, media_count: 0,
        created_at: null, updated_at: null, ...NO_FLAGS },
    ],
  }],
  subjects: [{
    link_id: 's1', subject_id: 'sub1', heading: 'Blind--Civil rights', subject_type: 'topical',
    vocabulary: 'lcsh', authority_id: 'sh85014899', display_order: 1,
  }],
  names: [{
    link_id: 'n1', name_id: 'name1', heading: 'Matson, Floyd W.', name_type: 'personal', dates: '1921-1993',
    role: 'author', display_order: 1,
  }],
  _restricted_fields: [],
};

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library" element={<LibraryRecordsPage />} />
          <Route path="/organizations/:orgId/library/create" element={<LibraryRecordPage />} />
          <Route path="/organizations/:orgId/library/:recordId" element={<LibraryRecordPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** Open a workspace section, by its id, from its own header (not the section rail). */
function openSection(id: string) {
  const section = document.getElementById(`section-${id}`)!;
  const header = within(section).getAllByRole('button')[0];
  if (header.getAttribute('aria-expanded') !== 'true') fireEvent.click(header);
}

/** Open an "Add …" area and return its form. */
async function openAdd(button: string, form = button) {
  fireEvent.click(await screen.findByRole('button', { name: button }));
  return screen.getByRole('form', { name: form });
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getShelvingLocations.mockResolvedValue({
    items: [{ location_id: 'loc1', name: 'Stacks', path: 'Stacks', code: 'ST', depth: 0 }], total: 1,
  } as never);
  lib.getLibraryTypes.mockImplementation((_org, kind) => Promise.resolve(
    kind === 'material-types' ? { items: MATERIALS, total: 2 } : { items: LOANS, total: 2 },
  ));
  lib.getLibrarySubjects.mockResolvedValue({ items: [], total: 0, limit: 10, offset: 0 });
  lib.getLibraryNames.mockResolvedValue({ items: [], total: 0, limit: 10, offset: 0 });
  lib.listBibMedia.mockResolvedValue({ media: [], count: 0 });
  reports.getRecordAuditHistory.mockResolvedValue({ entity_type: 'bib_record', entity_id: 'r1', items: [], total: 0, limit: 20, offset: 0 });
});

describe('LibraryRecordsPage', () => {
  it('lists records in a captioned table with row headers, a labelled search and a type filter', async () => {
    lib.getBibRecords.mockResolvedValue({ items: [RECORD], total: 1, limit: 25, offset: 0 });
    const { container } = renderAt('/organizations/org-1/library');

    const table = await screen.findByRole('table', { name: /library records by title/i });
    for (const name of ['Title', 'Type', 'Responsibility', 'Publication', 'Call number', 'Items']) {
      expect(within(table).getByRole('columnheader', { name })).toBeInTheDocument();
    }
    expect(within(table).getByRole('rowheader', { name: /Walking Alone/ })).toBeInTheDocument();
    expect(within(table).getByRole('link', { name: 'Walking Alone and Marching Together' })).toHaveAttribute(
      'href', '/organizations/org-1/library/r1',
    );
    expect(screen.getByRole('searchbox', { name: 'Search library records' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Record type' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'New library record' })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('1 record.'));
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('filters by type, announces the count and pages with named controls', async () => {
    const many = Array.from({ length: 25 }, (_, i) => ({ ...RECORD, bib_record_id: `r${i}`, title: `Title ${i}` }));
    lib.getBibRecords.mockResolvedValue({ items: many, total: 40, limit: 25, offset: 0 });
    renderAt('/organizations/org-1/library');

    await screen.findByRole('table', { name: /showing 1 to 25 of 40/i });
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('40 records. Showing 1 to 25.'));
    const pages = screen.getByRole('navigation', { name: 'Library record pages' });
    expect(within(pages).getByRole('button', { name: 'Previous page' })).toBeDisabled();

    fireEvent.change(screen.getByRole('combobox', { name: 'Record type' }), { target: { value: 'braille' } });
    await waitFor(() => expect(lib.getBibRecords).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ record_type: 'braille', offset: 0 })));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('40 records match in braille. Showing 1 to 25.'));

    fireEvent.click(within(pages).getByRole('button', { name: 'Next page' }));
    await waitFor(() => expect(lib.getBibRecords).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ offset: 25 })));
  });

  it('hides "New library record" without create permission', async () => {
    grant(['library.view']);
    lib.getBibRecords.mockResolvedValue({ items: [], total: 0, limit: 25, offset: 0 });
    renderAt('/organizations/org-1/library');
    expect(await screen.findByRole('heading', { name: 'No library records yet' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'New library record' })).not.toBeInTheDocument();
  });
});

describe('LibraryRecordPage — create', () => {
  it('groups fields in open sections, labels them, and focuses the first invalid field', async () => {
    const { container } = renderAt('/organizations/org-1/library/create');
    expect(await screen.findByRole('heading', { level: 1, name: /New library record/ })).toBeInTheDocument();
    for (const section of ['Title and responsibility', 'Publication', 'Description', 'Identifiers and classification', 'Notes', 'Public catalog']) {
      expect(screen.getByRole('button', { name: section })).toHaveAttribute('aria-expanded', 'true');
    }
    for (const label of ['Subtitle', 'Statement of responsibility', 'Edition', 'Place of publication', 'Publisher', 'Extent', 'Language', 'Series', 'Format notes', 'ISBN', 'ISSN', 'LC control number (LCCN)', 'OCLC number', 'Call number', 'Notes']) {
      expect(screen.getByLabelText(label)).toBeInTheDocument();
    }
    const title = screen.getByRole('textbox', { name: /^Title/ });
    expect(title).toBeRequired();
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.change(screen.getByLabelText(/Earliest year/), { target: { value: '1990' } });
    fireEvent.change(screen.getByLabelText(/Latest year/), { target: { value: '1980' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create record' }));
    expect((await screen.findAllByRole('alert'))[0]).toHaveTextContent('Enter a title.');
    await waitFor(() => expect(title).toHaveFocus());
    expect(title).toHaveAttribute('aria-invalid', 'true');
    expect(title.getAttribute('aria-describedby')).toContain('-error');
    expect(screen.getByLabelText(/Latest year/)).toHaveAttribute('aria-invalid', 'true');
    expect(lib.createBibRecord).not.toHaveBeenCalled();
  });

  it('creates a record with trimmed values and numeric years', async () => {
    lib.createBibRecord.mockResolvedValue({ ...RECORD, bib_record_id: 'new1' });
    lib.getBibRecord.mockResolvedValue({ ...RECORD, bib_record_id: 'new1' });
    renderAt('/organizations/org-1/library/create');
    await screen.findByRole('heading', { level: 1, name: /New library record/ });
    fireEvent.change(screen.getByRole('combobox', { name: /Record type/ }), { target: { value: 'audio' } });
    fireEvent.change(screen.getByRole('textbox', { name: /^Title/ }), { target: { value: '  Kernel Book  ' } });
    fireEvent.change(screen.getByLabelText(/Earliest year/), { target: { value: '1991' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create record' }));
    await waitFor(() => expect(lib.createBibRecord).toHaveBeenCalled());
    const body = lib.createBibRecord.mock.calls[0][1];
    expect(body).toMatchObject({ record_type: 'audio', title: 'Kernel Book', date_earliest: 1991, date_latest: null, subtitle: null });
  });
});

// The whole record workspace renders in each test, and axe checks it: about
// a second alone, but up to 5 under CI's coverage run, the default limit.
describe('LibraryRecordPage — existing record', { timeout: 15_000 }, () => {
  it('shows the record history, including holding and item changes, as readable text', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    reports.getRecordAuditHistory.mockResolvedValue({
      entity_type: 'bib_record', entity_id: 'r1', total: 2, limit: 20, offset: 0,
      items: [
        {
          event_id: 'e2', change_type: 'link_updated', changed_at: '2026-11-13T15:30:00+00:00',
          changed_by: 'u1', changed_by_name: 'Ada Librarian', changed_by_email: null, request_method: 'PATCH',
          changed_fields: ['status'], summary: 'Updated item: T0002',
          child_entity_type: 'bib_item', child_entity_id: 'i2', child_display_key: 'T0002',
          field_diffs: [{ field_name: 'status', old_value: 'available', new_value: 'checked_out' }],
        },
        {
          event_id: 'e1', change_type: 'created', changed_at: '2026-11-12T10:00:00+00:00',
          changed_by: 'u1', changed_by_name: 'Ada Librarian', changed_by_email: null, request_method: 'POST',
          changed_fields: [], summary: 'Created bib record', field_diffs: [],
        },
      ],
    });
    const { container } = renderAt('/organizations/org-1/library/r1');
    expect(await screen.findByRole('heading', { level: 2, name: /^Change history/ })).toBeInTheDocument();
    openSection('history');
    await waitFor(() => expect(reports.getRecordAuditHistory).toHaveBeenCalled());
    expect(reports.getRecordAuditHistory).toHaveBeenCalledWith('org-1', 'bib_record', 'r1', expect.anything());
    const list = await screen.findByRole('list', { name: 'Change history, newest first' });
    expect(within(list).getByText('Item T0002: Status changed from available to checked out.')).toBeInTheDocument();
    expect(within(list).getByText('Created bib record')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('shows holdings and items in accessible tables with row-named controls', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    const { container } = renderAt('/organizations/org-1/library/r1');
    expect(await screen.findByRole('heading', { level: 1, name: /Walking Alone and Marching Together\s*Braille/ })).toBeInTheDocument();

    const holdings = screen.getByRole('table', { name: '1 holding' });
    expect(within(holdings).getByRole('rowheader', { name: 'Holding 1: Stacks, TB HV1593' })).toBeInTheDocument();
    expect(within(holdings).getByRole('button', { name: 'Edit Holding 1: Stacks, TB HV1593' })).toBeInTheDocument();
    expect(within(holdings).getByRole('button', { name: 'Remove Holding 1: Stacks, TB HV1593' })).toBeInTheDocument();

    const items = screen.getByRole('table', { name: '2 items in Holding 1: Stacks, TB HV1593' });
    expect(within(items).getByRole('rowheader', { name: 'T0001' })).toBeInTheDocument();
    expect(within(items).getByRole('cell', { name: 'Checked out' })).toBeInTheDocument();
    expect(within(within(items).getByRole('list', { name: 'Flags' })).getByRole('listitem')).toHaveTextContent(
      'Damaged · May 2, 2019 · Water',
    );
    expect(within(items).getByRole('button', { name: 'Edit item T0001' })).toBeInTheDocument();
    expect(within(items).getByRole('button', { name: 'Remove item T0002 from Holding 1: Stacks, TB HV1593' })).toBeInTheDocument();

    expect(within(items).getAllByRole('cell', { name: 'With the holding' })).toHaveLength(2);
    expect(within(items).getByRole('button', { name: 'Media for item T0001: 2 files' })).toBeInTheDocument();
    expect(within(items).getByRole('columnheader', { name: 'Media' })).toBeInTheDocument();
    expect(within(items).queryByRole('columnheader', { name: 'Catalogued object' })).not.toBeInTheDocument();

    // Each add form waits behind its button.
    expect(screen.queryByRole('form', { name: 'Add a holding' })).not.toBeInTheDocument();
    expect(await openAdd('Add a holding')).toBeInTheDocument();
    expect(await openAdd('Add an item to Holding 1: Stacks, TB HV1593')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  // Names and subjects come from the library's own authority files, a
  // section each; opening one closes the others, as in every workspace.
  it('shows names, subjects and media in sections of their own', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    const { container } = renderAt('/organizations/org-1/library/r1');
    expect(await screen.findByRole('heading', { level: 1, name: /Walking Alone and Marching Together\s*Braille/ })).toBeInTheDocument();
    expect(screen.getByRole('table', { name: '1 holding' })).toBeInTheDocument();

    openSection('names');
    expect(screen.getByRole('button', { name: 'Remove Matson, Floyd W., author' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Matson, Floyd W.' })).toHaveAttribute(
      'href', '/organizations/org-1/library/names?edit=name1',
    );
    expect(screen.queryByRole('searchbox', { name: 'Find a name heading' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Add a name' }));
    expect(screen.getByRole('searchbox', { name: 'Find a name heading' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Role' })).toHaveFocus();
    expect(screen.queryByRole('table', { name: '1 holding' })).not.toBeInTheDocument();

    openSection('subjects');
    expect(screen.getByRole('button', { name: 'Remove subject Blind--Civil rights' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Blind--Civil rights' })).toHaveAttribute(
      'href', '/organizations/org-1/library/subjects?edit=sub1',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Add a subject' }));
    expect(screen.getByRole('searchbox', { name: 'Find a subject heading' })).toHaveFocus();

    openSection('media');
    await waitFor(() => expect(lib.listBibMedia).toHaveBeenCalledWith('org-1', { kind: 'record', recordId: 'r1' }));
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('adds an item, announces it, and stays ready for the next copy', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    const newItem = { ...RECORD.holdings![0].items[0], item_id: 'i3', barcode: 'T0003', enumeration: 'v.3' };
    lib.addBibItem.mockResolvedValue(newItem);
    renderAt('/organizations/org-1/library/r1');
    const form = await openAdd('Add an item to Holding 1: Stacks, TB HV1593');
    await waitFor(() => expect(within(form).getByLabelText(/^Barcode/)).toHaveFocus());

    lib.getBibRecord.mockResolvedValue({
      ...RECORD,
      holdings: [{ ...RECORD.holdings![0], items: [...RECORD.holdings![0].items, newItem] }],
    });
    fireEvent.change(within(form).getByLabelText(/^Barcode/), { target: { value: ' T0003 ' } });
    fireEvent.change(within(form).getByLabelText(/^Volume or part/), { target: { value: 'v.3' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add item' }));

    await waitFor(() => expect(lib.addBibItem).toHaveBeenCalledWith('org-1', 'r1', 'h1', expect.objectContaining({ barcode: 'T0003', enumeration: 'v.3', status: 'available' })));
    expect(await screen.findByRole('button', { name: 'Edit item T0003' })).toBeInTheDocument();
    await waitFor(() => expect(within(form).getByLabelText(/^Barcode/)).toHaveValue(''));
    expect(within(form).getByLabelText(/^Barcode/)).toHaveFocus();
    expect(screen.getAllByRole('status').some((s) => s.textContent === 'Added item T0003 to Holding 1: Stacks, TB HV1593.')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Done adding items' }));
    expect(screen.getByRole('button', { name: 'Add an item to Holding 1: Stacks, TB HV1593' })).toHaveFocus();
  });

  it('edits an item in a labelled form and returns focus to its Edit button', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    lib.updateBibItem.mockResolvedValue({ ...RECORD.holdings![0].items[0], status: 'missing' });
    renderAt('/organizations/org-1/library/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'Edit item T0001' }));
    const form = screen.getByRole('form', { name: 'Edit item T0001' });
    await waitFor(() => expect(within(form).getByLabelText(/^Barcode/)).toHaveFocus());
    fireEvent.change(within(form).getByRole('combobox', { name: 'Status' }), { target: { value: 'missing' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save item' }));
    await waitFor(() => expect(lib.updateBibItem).toHaveBeenCalledWith('org-1', 'r1', 'h1', 'i1', expect.objectContaining({ status: 'missing' })));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Edit item T0001' })).toHaveFocus());
  });

  it('sets a copy’s replacement cost, checking it is money', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    lib.updateBibItem.mockResolvedValue({ ...RECORD.holdings![0].items[0], replacement_cost: '35.00' });
    renderAt('/organizations/org-1/library/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'Edit item T0001' }));
    const form = screen.getByRole('form', { name: 'Edit item T0001' });
    const cost = within(form).getByLabelText(/^Replacement cost/);
    expect(cost).toHaveAccessibleDescription(/charged if a loan of it is declared lost/);
    fireEvent.change(cost, { target: { value: 'dear' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save item' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the replacement cost as an amount');
    expect(lib.updateBibItem).not.toHaveBeenCalled();
    fireEvent.change(cost, { target: { value: '$35' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save item' }));
    await waitFor(() => expect(lib.updateBibItem).toHaveBeenCalledWith('org-1', 'r1', 'h1', 'i1', expect.objectContaining({ replacement_cost: '35.00' })));
  });

  it('offers staff only the statuses staff set, and keeps a circulation status until changed', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    renderAt('/organizations/org-1/library/r1');
    const add = await openAdd('Add an item to Holding 1: Stacks, TB HV1593');
    const options = (form: HTMLElement) => within(within(form).getByRole('combobox', { name: /^Status/ }))
      .getAllByRole('option').map((o) => o.textContent);
    expect(options(add)).toEqual(['Available', 'In processing', 'Missing', 'Lost']);

    fireEvent.click(screen.getByRole('button', { name: 'Edit item T0002' }));
    const form = screen.getByRole('form', { name: 'Edit item T0002' });
    expect(options(form)).toEqual(['Available', 'In processing', 'Missing', 'Lost', 'Checked out (set by circulation)']);
    lib.updateBibItem.mockResolvedValue(RECORD.holdings![0].items[1]);
    fireEvent.change(within(form).getByLabelText(/^Barcode/), { target: { value: 'T0002b' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save item' }));
    await waitFor(() => expect(lib.updateBibItem).toHaveBeenCalledWith(
      'org-1', 'r1', 'h1', 'i2', expect.objectContaining({ barcode: 'T0002b', status: 'checked_out' }),
    ));
  });

  it('sets a flag with its date and reason, and clears one', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date(2026, 10, 30, 23, 30));  // late evening: the local date, not UTC's
    try {
      lib.getBibRecord.mockResolvedValue(RECORD);
      lib.updateBibItem.mockResolvedValue(RECORD.holdings![0].items[1]);
      const { container } = renderAt('/organizations/org-1/library/r1');
      fireEvent.click(await screen.findByRole('button', { name: 'Edit item T0002' }));
      const form = screen.getByRole('form', { name: 'Edit item T0002' });
      const flags = within(form).getByRole('group', { name: 'Flags' });
      expect(within(flags).queryByLabelText('Date withdrawn')).not.toBeInTheDocument();
      fireEvent.click(within(flags).getByRole('checkbox', { name: 'Withdrawn' }));
      expect(within(flags).getByLabelText('Date withdrawn')).toHaveValue('2026-11-30');
      fireEvent.change(within(flags).getByLabelText('Reason withdrawn'), { target: { value: ' Duplicate ' } });
      expect((await checkA11y(container)).violations).toEqual([]);
      fireEvent.click(within(form).getByRole('button', { name: 'Save item' }));
      await waitFor(() => expect(lib.updateBibItem).toHaveBeenCalledWith('org-1', 'r1', 'h1', 'i2', expect.objectContaining({
        withdrawn: true, withdrawn_on: '2026-11-30', withdrawn_reason: 'Duplicate', damaged: false,
      })));
      expect(lib.updateBibItem.mock.calls[0][4]).not.toHaveProperty('damaged_on');

      fireEvent.click(await screen.findByRole('button', { name: 'Edit item T0001' }));
      const other = screen.getByRole('form', { name: 'Edit item T0001' });
      const damaged = within(within(other).getByRole('group', { name: 'Flags' })).getByRole('checkbox', { name: 'Damaged' });
      expect(damaged).toBeChecked();
      expect(within(other).getByLabelText('What is damaged')).toHaveValue('Water');
      fireEvent.click(damaged);
      fireEvent.click(within(other).getByRole('button', { name: 'Save item' }));
      await waitFor(() => expect(lib.updateBibItem).toHaveBeenLastCalledWith('org-1', 'r1', 'h1', 'i1', expect.objectContaining({ damaged: false })));
      expect(lib.updateBibItem.mock.calls.at(-1)![4]).not.toHaveProperty('damaged_reason');
    } finally {
      vi.useRealTimers();
    }
  });

  it('says where a copy shelved apart or away for now is, and changes where it is', async () => {
    lib.getShelvingLocations.mockResolvedValue({
      items: [
        { location_id: 'loc1', name: 'Stacks', path: 'Stacks', code: 'ST', depth: 0 },
        { location_id: 'loc2', name: 'Annex', path: 'Annex', code: null, depth: 0 },
      ], total: 2,
    } as never);
    const apart = {
      ...RECORD.holdings![0].items[1],
      location_id: 'loc2', location_name: 'Annex', call_number: 'TB HV1593 c.2',
      // No longer in use, so not in the list: it stays an option while the copy is there.
      temporary_location_id: 'loc3', temporary_location_name: 'Bindery',
      effective_location_id: 'loc3', effective_location_name: 'Bindery', effective_call_number: 'TB HV1593 c.2',
    };
    lib.getBibRecord.mockResolvedValue({
      ...RECORD, holdings: [{ ...RECORD.holdings![0], items: [RECORD.holdings![0].items[0], apart] }],
    });
    lib.updateBibItem.mockResolvedValue(apart);
    const { container } = renderAt('/organizations/org-1/library/r1');
    const items = await screen.findByRole('table', { name: '2 items in Holding 1: Stacks, TB HV1593' });
    const row = within(items).getByRole('rowheader', { name: 'T0002' }).closest('tr')!;
    expect(within(row).getByRole('cell', { name: 'Annex · TB HV1593 c.2 For now: Bindery' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Edit item T0002' }));
    const form = screen.getByRole('form', { name: 'Edit item T0002' });
    const where = within(form).getByRole('group', { name: 'Where it is' });
    const shelvedAt = within(where).getByRole('combobox', { name: 'Shelved at' });
    const temporary = within(where).getByRole('combobox', { name: 'Temporary location' });
    const options = (select: HTMLElement) => within(select).getAllByRole('option').map((o) => o.textContent);
    await waitFor(() => expect(options(shelvedAt)).toEqual(['With its holding (Stacks)', 'Stacks (ST)', 'Annex']));
    expect(shelvedAt).toHaveValue('loc2');
    expect(options(temporary)).toEqual(['None', 'Bindery', 'Stacks (ST)', 'Annex']);
    expect(temporary).toHaveValue('loc3');
    const call = within(where).getByRole('textbox', { name: 'Call number' });
    expect(call).toHaveValue('TB HV1593 c.2');
    expect(call).toHaveAccessibleDescription("Leave empty to use the holding's: TB HV1593.");
    expect((await checkA11y(container)).violations).toEqual([]);

    // Back on the shelf with the rest of its holding.
    fireEvent.change(temporary, { target: { value: '' } });
    fireEvent.change(shelvedAt, { target: { value: '' } });
    fireEvent.change(call, { target: { value: ' ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save item' }));
    await waitFor(() => expect(lib.updateBibItem).toHaveBeenCalledWith('org-1', 'r1', 'h1', 'i2', expect.objectContaining({
      location_id: null, temporary_location_id: null, call_number: null,
    })));
  });

  it('adds a copy that is somewhere else for now', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    lib.addBibItem.mockResolvedValue({ ...RECORD.holdings![0].items[0], item_id: 'i3', barcode: 'T0003' });
    renderAt('/organizations/org-1/library/r1');
    const form = await openAdd('Add an item to Holding 1: Stacks, TB HV1593');
    const temporary = within(form).getByRole('combobox', { name: 'Temporary location' });
    await waitFor(() => expect(within(temporary).getAllByRole('option')).toHaveLength(2));
    fireEvent.change(temporary, { target: { value: 'loc1' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add item' }));
    await waitFor(() => expect(lib.addBibItem).toHaveBeenCalledWith('org-1', 'r1', 'h1', expect.objectContaining({
      location_id: null, temporary_location_id: 'loc1', call_number: null,
    })));
  });

  it('says what a copy is and how it lends, and changes them', async () => {
    const typed = {
      ...RECORD.holdings![0].items[1],
      material_type_id: 'mt1', material_type_name: 'Braille volume', loan_type_id: 'lt1', loan_type_name: 'Standard loan',
      // No longer in use, so not in the list: it stays an option while the copy has it.
      temporary_loan_type_id: 'lt9', temporary_loan_type_name: 'Two-hour reserve',
      effective_loan_type_id: 'lt9', effective_loan_type_name: 'Two-hour reserve',
    };
    lib.getBibRecord.mockResolvedValue({
      ...RECORD, holdings: [{ ...RECORD.holdings![0], items: [RECORD.holdings![0].items[0], typed] }],
    });
    lib.updateBibItem.mockResolvedValue(typed);
    const { container } = renderAt('/organizations/org-1/library/r1');
    const items = await screen.findByRole('table', { name: '2 items in Holding 1: Stacks, TB HV1593' });
    const typeColumn = within(items).getAllByRole('columnheader').findIndex((h) => h.textContent === 'Type');
    const typeCell = (row: number) => within(within(items).getAllByRole('row')[row + 1]).getAllByRole('cell')[typeColumn - 1];
    expect(typeCell(0)).toHaveTextContent(/^—$/);
    expect(typeCell(1)).toHaveAccessibleName('Braille volume · Standard loan For now: Two-hour reserve');

    fireEvent.click(screen.getByRole('button', { name: 'Edit item T0002' }));
    const form = screen.getByRole('form', { name: 'Edit item T0002' });
    const group = within(form).getByRole('group', { name: 'What it is and how it lends' });
    const material = within(group).getByRole('combobox', { name: 'Material type' });
    const loan = within(group).getByRole('combobox', { name: 'Loan type' });
    const forNow = within(group).getByRole('combobox', { name: 'Loan type for now' });
    const options = (select: HTMLElement) => within(select).getAllByRole('option').map((o) => o.textContent);
    await waitFor(() => expect(options(material)).toEqual(['Not set', 'Braille volume (BR)', 'Audio CD']));
    expect(options(loan)).toEqual(['Not set', 'Standard loan', 'Reading room only']);
    expect(options(forNow)).toEqual(['None', 'Two-hour reserve', 'Standard loan', 'Reading room only']);
    expect([material, loan, forNow].map((s) => (s as HTMLSelectElement).value)).toEqual(['mt1', 'lt1', 'lt9']);
    expect(within(group).getByRole('link', { name: 'Material and loan types' })).toHaveAttribute(
      'href', '/organizations/org-1/library/types',
    );
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.change(material, { target: { value: 'mt2' } });
    fireEvent.change(forNow, { target: { value: '' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save item' }));
    await waitFor(() => expect(lib.updateBibItem).toHaveBeenCalledWith('org-1', 'r1', 'h1', 'i2', expect.objectContaining({
      material_type_id: 'mt2', loan_type_id: 'lt1', temporary_loan_type_id: null,
    })));
  });

  it('removes an item and moves focus to the items heading', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    lib.deleteBibItem.mockResolvedValue({ message: 'ok' });
    renderAt('/organizations/org-1/library/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'Remove item T0002 from Holding 1: Stacks, TB HV1593' }));
    await waitFor(() => expect(lib.deleteBibItem).toHaveBeenCalledWith('org-1', 'r1', 'h1', 'i2'));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Items in Holding 1: Stacks, TB HV1593' })).toHaveFocus());
  });

  it('shows a server error (duplicate barcode) in the item form', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    lib.addBibItem.mockRejectedValue(new Error('Another item in this organization already has that barcode'));
    renderAt('/organizations/org-1/library/r1');
    const form = await openAdd('Add an item to Holding 1: Stacks, TB HV1593');
    fireEvent.change(within(form).getByLabelText(/^Barcode/), { target: { value: 'T0001' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add item' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('already has that barcode');
    expect(within(form).getByLabelText(/^Barcode/)).toHaveFocus();
  });

  it('adds a holding and focuses its Edit button', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    const added = { ...RECORD.holdings![0], holding_id: 'h2', call_number: 'TB2', items: [] };
    lib.addBibHolding.mockResolvedValue(added);
    renderAt('/organizations/org-1/library/r1');
    const form = await openAdd('Add a holding');
    lib.getBibRecord.mockResolvedValue({ ...RECORD, holdings: [...RECORD.holdings!, added] });
    fireEvent.change(within(form).getByLabelText('Local call number'), { target: { value: 'TB2' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add holding' }));
    await waitFor(() => expect(lib.addBibHolding).toHaveBeenCalledWith('org-1', 'r1', expect.objectContaining({ call_number: 'TB2' })));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Edit Holding 2: Stacks, TB2' })).toHaveFocus());
  });

  it('leaves hidden fields out of the page and the save', async () => {
    lib.getBibRecord.mockResolvedValue({ ...RECORD, notes: undefined, _restricted_fields: ['notes'] });
    lib.updateBibRecord.mockResolvedValue(RECORD);
    renderAt('/organizations/org-1/library/r1');
    await screen.findByRole('heading', { level: 1, name: /Walking Alone/ });
    expect(screen.queryByRole('button', { name: /^Notes/ })).not.toBeInTheDocument();
    const edition = screen.getByRole('textbox', { name: 'Edition' });
    fireEvent.change(edition, { target: { value: '2nd ed.' } });
    fireEvent.blur(edition);
    await waitFor(() => expect(lib.updateBibRecord).toHaveBeenCalled());
    expect(lib.updateBibRecord.mock.calls[0][2]).toMatchObject({ edition: '2nd ed.' });
    expect(lib.updateBibRecord.mock.calls[0][2]).not.toHaveProperty('notes');
  });

  it('never saves a record without a type, though the select offers an empty choice', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    renderAt('/organizations/org-1/library/r1');
    const type = await screen.findByRole('combobox', { name: /Record type/ });
    fireEvent.change(type, { target: { value: '' } });
    fireEvent.blur(type);
    expect((await screen.findAllByRole('alert'))[0]).toHaveTextContent('Choose a record type.');
    expect(lib.updateBibRecord).not.toHaveBeenCalled();
  });

  it('saves as it is edited, and not while a field is wrong', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    lib.updateBibRecord.mockImplementation(async (_o, _r, body) => ({ ...RECORD, ...body }) as never);
    renderAt('/organizations/org-1/library/r1');
    const title = await screen.findByRole('textbox', { name: /^Title/ });
    expect(screen.queryByRole('button', { name: /Save changes/ })).not.toBeInTheDocument();
    fireEvent.change(title, { target: { value: ' ' } });
    fireEvent.blur(title);
    expect((await screen.findAllByRole('alert'))[0]).toHaveTextContent('Not saved yet');
    expect(title).toHaveAttribute('aria-invalid', 'true');
    expect(lib.updateBibRecord).not.toHaveBeenCalled();
    // Put back as it was: nothing to send, and nothing wrong.
    fireEvent.change(title, { target: { value: RECORD.title } });
    fireEvent.blur(title);
    await waitFor(() => expect(screen.queryByText(/Not saved yet/)).not.toBeInTheDocument());
    expect(lib.updateBibRecord).not.toHaveBeenCalled();
    fireEvent.change(title, { target: { value: 'Walking Alone' } });
    fireEvent.blur(title);
    await waitFor(() => expect(lib.updateBibRecord).toHaveBeenCalledWith('org-1', 'r1', expect.objectContaining({ title: 'Walking Alone' })));
  });

  it('is read-only without edit permission', async () => {
    grant(['library.view']);
    lib.getBibRecord.mockResolvedValue(RECORD);
    const { container } = renderAt('/organizations/org-1/library/r1');
    await screen.findByRole('heading', { level: 1, name: /Walking Alone/ });
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.getByText(RECORD.title!, { selector: 'dd' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Edit item/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add a holding' })).not.toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });
});
