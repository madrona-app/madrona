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
import type { BibRecord, LibraryRecordList } from '../../lib/api/library';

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
    updateBibRecord: vi.fn(),
    updateBibHolding: vi.fn(),
    exportMarc: vi.fn(),
    rebuildLibrarySearchIndex: vi.fn(),
    getShelvingLocations: vi.fn(),
    getLibraryTypes: vi.fn(),
    getLibraryNames: vi.fn(),
    getLibrarySubjects: vi.fn(),
    listBibMedia: vi.fn(),
  };
});
vi.mock('../../lib/api/reports', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/reports')>();
  return { ...actual, getRecordAuditHistory: vi.fn() };
});

const lib = vi.mocked(libraryApi);
const perms = vi.mocked(usePermissionsHook.usePermissions);

const RECORD = {
  bib_record_id: 'r1', organization_id: 'org-1', record_type: 'book', title: 'Alpha', holding_count: 1, item_count: 1,
  suppressed: false, _restricted_fields: [],
  holdings: [{
    holding_id: 'h1', bib_record_id: 'r1', location_id: null, location_name: null, location_code: null,
    call_number: 'QA1', holdings_statement: null, shelving_notes: null, public_note: null, staff_note: null,
    suppressed: true, items: [], created_at: null, updated_at: null,
  }],
  subjects: [], names: [],
} as BibRecord;

const LIST: LibraryRecordList = {
  items: [RECORD], total: 1, limit: 25, offset: 0,
  facets: {
    language: [{ value: 'English', count: 12 }, { value: 'French', count: 3 }],
    subject: [{ value: 'Examples', count: 7 }],
    name: [],
    location: [{ value: 'Main', count: 15 }, { value: 'Main, Reading Room', count: 9 }],
  },
};

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/organizations/:orgId/library" element={<LibraryRecordsPage />} />
          <Route path="/organizations/:orgId/library/:recordId" element={<LibraryRecordPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const lastQuery = () => lib.getBibRecords.mock.calls.at(-1)?.[1];

beforeEach(() => {
  vi.clearAllMocks();
  perms.mockReturnValue({
    hasPermission: vi.fn().mockReturnValue(true),
    hasAnyPermission: vi.fn().mockReturnValue(true),
    hasAllPermissions: vi.fn().mockReturnValue(true),
  } as never);
  lib.getBibRecords.mockResolvedValue(LIST);
  lib.getShelvingLocations.mockResolvedValue({ items: [], total: 0 } as never);
  lib.getLibraryTypes.mockResolvedValue({ items: [], total: 0 });
  lib.getLibrarySubjects.mockResolvedValue({ items: [], total: 0, limit: 10, offset: 0 });
  lib.getLibraryNames.mockResolvedValue({ items: [], total: 0, limit: 10, offset: 0 });
  lib.listBibMedia.mockResolvedValue({ media: [], count: 0 });
  vi.mocked(reportsApi.getRecordAuditHistory).mockResolvedValue({
    entity_type: 'bib_record', entity_id: 'r1', items: [], total: 0, limit: 20, offset: 0,
  });
});

describe('LibraryRecordsPage filters', () => {
  it('offers counts from the index as checkboxes, shows the filters in use and clears them', async () => {
    const { container } = renderAt('/organizations/org-1/library');
    const filters = await screen.findByRole('region', { name: 'Filters' });
    const language = await within(filters).findByRole('group', { name: 'Language' });
    expect(within(language).getByRole('checkbox', { name: 'English (12)' })).not.toBeChecked();
    expect(within(filters).getByRole('group', { name: 'Shelving location' })).toBeInTheDocument();
    expect(within(filters).queryByRole('group', { name: 'Name' })).not.toBeInTheDocument(); // no values
    expect((await checkA11y(container)).violations).toEqual([]);

    fireEvent.click(within(language).getByRole('checkbox', { name: 'French (3)' }));
    await waitFor(() => expect(lastQuery()).toMatchObject({ language: ['French'], offset: 0 }));
    fireEvent.click(within(filters).getByRole('checkbox', { name: 'Examples (7)' }));
    await waitFor(() => expect(lastQuery()).toMatchObject({ language: ['French'], subject: ['Examples'] }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('1 record matches, with 2 filters.'));

    const inUse = within(filters).getByRole('list', { name: 'Filters in use' });
    fireEvent.click(within(inUse).getByRole('button', { name: 'Remove filter Language: French' }));
    await waitFor(() => expect(lastQuery()).not.toHaveProperty('language'));
    fireEvent.click(within(filters).getByRole('button', { name: 'Clear all filters' }));
    await waitFor(() => expect(lastQuery()).not.toHaveProperty('subject'));
  });

  it('a chosen value missing from the new counts still shows, so it can be cleared', async () => {
    renderAt('/organizations/org-1/library');
    const french = await screen.findByRole('checkbox', { name: 'French (3)' });
    // The next answer no longer counts French (say a search narrowed it away).
    lib.getBibRecords.mockResolvedValue({ ...LIST, facets: { language: [{ value: 'English', count: 1 }] } });
    fireEvent.click(french);
    await waitFor(() => expect(lastQuery()).toMatchObject({ language: ['French'] }));
    expect(await screen.findByRole('checkbox', { name: 'French' })).toBeChecked();
  });

  it('years, availability and sort work without the index too', async () => {
    lib.getBibRecords.mockResolvedValue({ ...LIST, facets: null });
    renderAt('/organizations/org-1/library');
    expect(await screen.findByText(/appear when the search index is running/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole('textbox', { name: 'From' }), { target: { value: '1900' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'To' }), { target: { value: '19' } }); // not yet a whole year
    await waitFor(() => expect(lastQuery()).toMatchObject({ year_from: 1900 }));
    expect(lastQuery()).toMatchObject({ year_to: 19 });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Only records with a copy available' }));
    await waitFor(() => expect(lastQuery()).toMatchObject({ available: true }));
    fireEvent.change(screen.getByRole('combobox', { name: 'Sort by' }), { target: { value: 'year_desc' } });
    await waitFor(() => expect(lastQuery()).toMatchObject({ sort: 'year_desc', offset: 0 }));
  });

  it('exports exactly the filtered list', async () => {
    lib.exportMarc.mockResolvedValue({ blob: new Blob(['x']), filename: 'library-records.xml' });
    Object.assign(URL, { createObjectURL: vi.fn().mockReturnValue('blob:x'), revokeObjectURL: vi.fn() });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    renderAt('/organizations/org-1/library');
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Examples (7)' }));
    await waitFor(() => expect(lastQuery()).toMatchObject({ subject: ['Examples'] }));
    const form = screen.getByRole('form', { name: 'Export as MARC' });
    fireEvent.click(within(form).getByRole('button', { name: /Export 1 matching record/ }));
    await waitFor(() => expect(lib.exportMarc).toHaveBeenCalledWith('org-1', expect.objectContaining({
      format: 'marcxml', subject: ['Examples'],
    })));
    click.mockRestore();
  });

  it('rebuilds the search index on request', async () => {
    lib.rebuildLibrarySearchIndex.mockResolvedValue({ indexed: 42, errors: 0 });
    renderAt('/organizations/org-1/library');
    fireEvent.click(await screen.findByRole('button', { name: 'Rebuild search index' }));
    expect(await screen.findByText('Search index rebuilt: 42 records.')).toBeInTheDocument();
    expect(lib.rebuildLibrarySearchIndex).toHaveBeenCalledWith('org-1');
  });
});

describe('Hiding from the public catalog', () => {
  it('a record', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    lib.updateBibRecord.mockResolvedValue({ ...RECORD, suppressed: true });
    renderAt('/organizations/org-1/library/r1');
    await screen.findByRole('heading', { level: 1 });
    fireEvent.click(within(document.getElementById('section-catalog')!).getAllByRole('button')[0]);
    const box = await screen.findByRole('checkbox', { name: 'Hide this record from the public catalog' });
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription(/shows every record that is not hidden/);
    // Saved as soon as it is ticked: no Save button.
    fireEvent.click(box);
    await waitFor(() => expect(lib.updateBibRecord).toHaveBeenCalledWith('org-1', 'r1', expect.objectContaining({ suppressed: true })));
  });

  it('a holding, which says so in the holdings table', async () => {
    lib.getBibRecord.mockResolvedValue(RECORD);
    lib.updateBibHolding.mockResolvedValue({ ...RECORD.holdings![0], suppressed: false });
    renderAt('/organizations/org-1/library/r1');
    const table = await screen.findByRole('table', { name: '1 holding' });
    expect(within(table).getByText('Hidden from the public catalog')).toBeInTheDocument();
    fireEvent.click(within(table).getByRole('button', { name: /^Edit / }));
    const box = await screen.findByRole('checkbox', { name: 'Hide this holding from the public catalog' });
    expect(box).toBeChecked();
    fireEvent.click(box);
    fireEvent.submit(box.closest('form')!);
    await waitFor(() => expect(lib.updateBibHolding).toHaveBeenCalledWith(
      'org-1', 'r1', 'h1', expect.objectContaining({ suppressed: false }),
    ));
  });
});
