import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryNamesPage from '../../pages/library/LibraryNamesPage';
import LibrarySubjectsPage from '../../pages/library/LibrarySubjectsPage';
import LibraryLocationsPage from '../../pages/library/LibraryLocationsPage';
import LibraryRecordPage from '../../pages/library/LibraryRecordWorkspacePage';
import * as libraryApi from '../../lib/api/library';
import * as reportsApi from '../../lib/api/reports';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import type { BibRecord, LibraryName, LibrarySubject, ShelvingLocation } from '../../lib/api/library';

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
  const mocked: Record<string, unknown> = { ...actual };
  for (const key of Object.keys(actual)) {
    if (typeof (actual as Record<string, unknown>)[key] === 'function' && !key.endsWith('Label')) mocked[key] = vi.fn();
  }
  return mocked;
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

const KELLER: LibraryName = {
  name_id: 'n1', name_type: 'personal', heading: 'Keller, Helen, 1880-1968', dates: '1880-1968',
  variant_forms: ['Keller, Helen Adams'], lcnaf_id: 'n79005614', viaf_id: null, notes: null,
  record_count: 3, created_at: null, updated_at: null,
};
const NFB: LibraryName = {
  ...KELLER, name_id: 'n2', name_type: 'corporate', heading: 'National Federation of the Blind',
  dates: null, variant_forms: null, lcnaf_id: null, record_count: 0,
};
const BLIND: LibrarySubject = {
  subject_id: 's1', heading: 'Blind -- Education', subject_type: 'topical', vocabulary: 'lcsh',
  authority_id: 'sh85014897', notes: null, record_count: 1, created_at: null, updated_at: null,
};

const loc = (id: string, name: string, path: string, depth: number, parent: string | null, extra: Partial<ShelvingLocation> = {}): ShelvingLocation => ({
  location_id: id, parent_id: parent, name, code: null, path, depth, notes: null, is_active: true,
  sort_order: 0, holding_count: 0, item_count: 0, child_count: 0, created_at: null, updated_at: null, ...extra,
});
const LOCATIONS = [
  loc('main', 'Main Library', 'Main Library', 0, null, { child_count: 1, code: 'MAIN' }),
  loc('room', 'Reading Room', 'Main Library, Reading Room', 1, 'main', { child_count: 1 }),
  loc('range', 'Range 3', 'Main Library, Reading Room, Range 3', 2, 'room', { holding_count: 4 }),
  loc('annex', 'Annex', 'Annex', 0, null),
];

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library/names" element={<LibraryNamesPage />} />
          <Route path="/organizations/:orgId/library/subjects" element={<LibrarySubjectsPage />} />
          <Route path="/organizations/:orgId/library/locations" element={<LibraryLocationsPage />} />
          <Route path="/organizations/:orgId/library/:recordId" element={<LibraryRecordPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLibraryNames.mockResolvedValue({ items: [KELLER, NFB], total: 2, limit: 25, offset: 0 });
  lib.getLibrarySubjects.mockResolvedValue({ items: [BLIND], total: 1, limit: 25, offset: 0 });
  lib.getShelvingLocations.mockResolvedValue({ items: LOCATIONS, total: LOCATIONS.length });
  lib.getLibraryTypes.mockResolvedValue({ items: [], total: 0 });
  lib.listBibMedia.mockResolvedValue({ media: [], count: 0 });
  reports.getRecordAuditHistory.mockResolvedValue({ entity_type: 'bib_record', entity_id: 'r1', items: [], total: 0, limit: 20, offset: 0 });
});

describe('LibraryNamesPage', () => {
  it('lists name headings in an accessible table, with search and a type filter', async () => {
    const { container } = renderAt('/organizations/org-1/library/names');
    const table = await screen.findByRole('table', { name: 'Names by heading' });
    for (const name of ['Heading', 'Type', 'LC identifier', 'Records']) {
      expect(within(table).getByRole('columnheader', { name })).toBeInTheDocument();
    }
    expect(within(table).getByRole('rowheader', { name: /Keller, Helen/ })).toBeInTheDocument();
    expect(within(table).getByRole('cell', { name: 'n79005614' })).toBeInTheDocument();
    expect(within(table).getByRole('cell', { name: 'Organization' })).toBeInTheDocument();
    expect(screen.getByRole('searchbox', { name: 'Search names' })).toBeInTheDocument();

    fireEvent.change(screen.getByRole('combobox', { name: 'Type' }), { target: { value: 'corporate' } });
    await waitFor(() => expect(lib.getLibraryNames).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ name_type: 'corporate' })));
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('adds a name with its variant forms, one per line, and announces it', async () => {
    lib.createLibraryName.mockResolvedValue({ ...KELLER, name_id: 'n9', heading: 'Braille, Louis, 1809-1852' });
    renderAt('/organizations/org-1/library/names');
    fireEvent.click(await screen.findByRole('button', { name: 'New name' }));
    const form = await screen.findByRole('form', { name: 'New name' });
    fireEvent.change(within(form).getByLabelText('Heading'), { target: { value: '  Braille, Louis, 1809-1852 ' } });
    fireEvent.change(within(form).getByLabelText('Other forms of the name'), { target: { value: 'Braille, L.\n\n Braille, Louis ' } });
    fireEvent.change(within(form).getByLabelText('LC name authority ID'), { target: { value: 'n80058935' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add name' }));
    await waitFor(() => expect(lib.createLibraryName).toHaveBeenCalledWith('org-1', expect.objectContaining({
      heading: 'Braille, Louis, 1809-1852', name_type: 'personal',
      variant_forms: ['Braille, L.', 'Braille, Louis'], lcnaf_id: 'n80058935', dates: null,
    })));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Added Braille, Louis, 1809-1852.'));
  });

  it('opens the name named in ?edit= and shows why it cannot be deleted', async () => {
    lib.getLibraryName.mockResolvedValue(KELLER);
    lib.deleteLibraryName.mockRejectedValue(new Error('Keller, Helen, 1880-1968 is on 3 records. Remove it from them first.'));
    renderAt('/organizations/org-1/library/names?edit=n1');
    const form = await screen.findByRole('form', { name: 'Edit Keller, Helen, 1880-1968' });
    expect(within(form).getByLabelText('Heading')).toHaveValue('Keller, Helen, 1880-1968');
    expect(within(form).getByLabelText('Other forms of the name')).toHaveValue('Keller, Helen Adams');
    fireEvent.click(within(form).getByRole('button', { name: 'Delete name' }));
    const confirm = await screen.findByRole('dialog', { name: 'Delete Keller, Helen, 1880-1968?' });
    expect(confirm).toHaveTextContent('on 3 records');
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete name' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('is on 3 records');
  });

  it('shows the heading read-only to someone who may only view', async () => {
    grant(['library.view']);
    lib.getLibraryName.mockResolvedValue(KELLER);
    renderAt('/organizations/org-1/library/names?edit=n1');
    expect(await screen.findByText('Keller, Helen Adams')).toBeInTheDocument();
    expect(screen.queryByRole('form')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New name' })).not.toBeInTheDocument();
  });
});

describe('LibrarySubjectsPage', () => {
  it('lists subjects with their vocabulary and adds one', async () => {
    lib.createLibrarySubject.mockResolvedValue({ ...BLIND, subject_id: 's2', heading: 'Braille books' });
    const { container } = renderAt('/organizations/org-1/library/subjects');
    const table = await screen.findByRole('table', { name: 'Subjects by heading' });
    expect(within(table).getByRole('rowheader', { name: 'Blind -- Education' })).toBeInTheDocument();
    expect(within(table).getByRole('cell', { name: /LCSH\s*sh85014897/ })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.change(screen.getByRole('combobox', { name: 'Vocabulary' }), { target: { value: 'lcgft' } });
    await waitFor(() => expect(lib.getLibrarySubjects).toHaveBeenLastCalledWith('org-1', expect.objectContaining({ vocabulary: 'lcgft' })));

    fireEvent.click(screen.getByRole('button', { name: 'New subject' }));
    const form = await screen.findByRole('form', { name: 'New subject' });
    fireEvent.change(within(form).getByLabelText('Heading'), { target: { value: 'Braille books' } });
    fireEvent.change(within(form).getByLabelText('Type'), { target: { value: 'genre_form' } });
    fireEvent.change(within(form).getByLabelText('Vocabulary'), { target: { value: 'lcgft' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add subject' }));
    await waitFor(() => expect(lib.createLibrarySubject).toHaveBeenCalledWith('org-1', expect.objectContaining({
      heading: 'Braille books', subject_type: 'genre_form', vocabulary: 'lcgft', authority_id: null,
    })));
  });
});

describe('LibraryLocationsPage', () => {
  it('shows the location tree with each row named by its full path', async () => {
    const { container } = renderAt('/organizations/org-1/library/locations');
    const table = await screen.findByRole('table', { name: /Shelving locations/ });
    expect(within(table).getByRole('button', { name: 'Main Library, Reading Room, Range 3' })).toBeInTheDocument();
    expect(within(table).getByRole('button', { name: 'Add a location inside Main Library, Reading Room' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(screen.getByRole('checkbox', { name: 'Show locations no longer in use' }));
    await waitFor(() => expect(lib.getShelvingLocations).toHaveBeenCalledWith('org-1', { include_inactive: true }));
  });

  it('adds a location inside another, preselecting it', async () => {
    lib.createShelvingLocation.mockResolvedValue(loc('new', 'Range 4', 'Main Library, Reading Room, Range 4', 2, 'room'));
    renderAt('/organizations/org-1/library/locations');
    fireEvent.click(await screen.findByRole('button', { name: 'Add a location inside Main Library, Reading Room' }));
    const form = await screen.findByRole('form', { name: 'New shelving location' });
    expect(within(form).getByLabelText('Inside')).toHaveValue('room');
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Range 4' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add location' }));
    await waitFor(() => expect(lib.createShelvingLocation).toHaveBeenCalledWith('org-1', expect.objectContaining({
      name: 'Range 4', parent_id: 'room', sort_order: 0, is_active: true,
    })));
  });

  it('counts copies there as a reason it cannot be deleted', async () => {
    lib.getShelvingLocations.mockResolvedValue({
      items: [...LOCATIONS.slice(0, 3), { ...LOCATIONS[3], item_count: 2 }], total: LOCATIONS.length,
    });
    renderAt('/organizations/org-1/library/locations');
    fireEvent.click(await screen.findByRole('button', { name: 'Annex' }));
    const form = await screen.findByRole('form', { name: 'Edit Annex' });
    fireEvent.click(within(form).getByRole('button', { name: 'Delete location' }));
    const confirm = await screen.findByRole('dialog', { name: 'Delete Annex?' });
    expect(confirm).toHaveTextContent('Holdings or copies are here or it has locations inside it, so it cannot be deleted.');
  });

  it('shows someone who may only view how many copies are there', async () => {
    grant(['library.view']);
    lib.getShelvingLocations.mockResolvedValue({
      items: [...LOCATIONS.slice(0, 3), { ...LOCATIONS[3], item_count: 2 }], total: LOCATIONS.length,
    });
    renderAt('/organizations/org-1/library/locations');
    fireEvent.click(await screen.findByRole('button', { name: 'Annex' }));
    const term = await screen.findByText('Copies shelved apart from their holding, or here for now');
    expect(term.nextElementSibling).toHaveTextContent('2');
  });

  it('never offers a location, or one inside it, as its own parent', async () => {
    renderAt('/organizations/org-1/library/locations');
    fireEvent.click(await screen.findByRole('button', { name: 'Main Library' }));
    const form = await screen.findByRole('form', { name: 'Edit Main Library' });
    const options = within(within(form).getByLabelText('Inside')).getAllByRole('option').map((o) => o.textContent);
    expect(options).toEqual(['Nothing (a top-level location)', 'Annex']);
  });
});

describe('Record page: new headings and item media', () => {
  const RECORD: BibRecord = {
    bib_record_id: 'r1', organization_id: 'org-1', record_type: 'book', title: 'The Story of My Life',
    holding_count: 1, item_count: 1, subjects: [], names: [], _restricted_fields: [],
    holdings: [{
      holding_id: 'h1', bib_record_id: 'r1', location_id: 'range', location_name: 'Main Library, Reading Room, Range 3',
      location_code: null, call_number: 'HV1624', holdings_statement: null, shelving_notes: null,
      public_note: null, staff_note: null, created_at: null, updated_at: null,
      items: [{
        item_id: 'i1', holding_id: 'h1', barcode: 'B0001', copy_number: '1', enumeration: null, chronology: null,
        status: 'available', condition_note: null, media_count: 1, created_at: null, updated_at: null,
      }],
    }],
  };

  it('adds a name that is not in the authority file yet, and puts it on the record', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    lib.createLibraryName.mockResolvedValue({ ...KELLER, name_id: 'n-new', heading: 'Sullivan, Anne, 1866-1936' });
    lib.addBibName.mockResolvedValue({ link_id: 'l1', name_id: 'n-new', heading: 'Sullivan, Anne, 1866-1936', name_type: 'personal', dates: null, role: 'editor', display_order: 1 });
    renderAt('/organizations/org-1/library/r1');
    await screen.findByRole('heading', { level: 1, name: /The Story of My Life/ });
    fireEvent.click(within(document.getElementById('section-names')!).getAllByRole('button')[0]);
    fireEvent.click(screen.getByRole('button', { name: 'Add a name' }));
    fireEvent.change(screen.getByRole('combobox', { name: 'Role' }), { target: { value: 'editor' } });
    fireEvent.click(screen.getByText('Not in the list? Add a new name'));
    const form = screen.getByRole('form', { name: 'New name' });
    fireEvent.change(within(form).getByLabelText('Heading'), { target: { value: 'Sullivan, Anne, 1866-1936' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add name as editor' }));
    await waitFor(() => expect(lib.createLibraryName).toHaveBeenCalledWith('org-1', expect.objectContaining({ heading: 'Sullivan, Anne, 1866-1936', name_type: 'personal' })));
    await waitFor(() => expect(lib.addBibName).toHaveBeenCalledWith('org-1', 'r1', 'n-new', 'editor'));
  });

  it('opens an item’s media in a dialog named for the item', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    lib.listBibMedia.mockImplementation(async (_org, target) => (
      target.kind === 'item'
        ? { media: [{ media_id: 'm1', is_primary: true, sort_order: 0, caption_override: null, usage_type: 'bookplate', filename: 'plate.jpg', media_type: 'image', mime_type: 'image/jpeg', title: 'Bookplate', thumbnail_url: null, preview_url: null, url: null }], count: 1 }
        : { media: [], count: 0 }
    ));
    renderAt('/organizations/org-1/library/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'Media for item B0001: 1 file' }));
    const dialog = await screen.findByRole('dialog', { name: 'Media for item B0001' });
    await waitFor(() => expect(lib.listBibMedia).toHaveBeenCalledWith('org-1', { kind: 'item', recordId: 'r1', holdingId: 'h1', itemId: 'i1' }));
    expect(await within(dialog).findByRole('heading', { level: 3, name: /Photographs of item B0001 \(1\)/ })).toBeInTheDocument();
  });
});
