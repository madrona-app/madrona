import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { LibraryCopyNotes } from '../../components/library/LibraryCopyNotes';
import * as libraryApi from '../../lib/api/library';
import type { BibCopyNote, BibHolding } from '../../lib/api/library';
import { checkA11y } from '../a11y';

vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return { ...actual, addBibCopyNote: vi.fn(), updateBibCopyNote: vi.fn(), deleteBibCopyNote: vi.fn() };
});
const lib = vi.mocked(libraryApi);

const HOLDINGS: BibHolding[] = [{
  holding_id: 'h1', bib_record_id: 'r1', location_id: 'l1', location_name: 'Rare Book Room', location_code: 'RB',
  call_number: 'PR3560 1667', holdings_statement: null, shelving_notes: null, public_note: null, staff_note: null,
  suppressed: false,
  items: [
    { item_id: 'i1', holding_id: 'h1', barcode: 'RB-0001', copy_number: '1', enumeration: null, chronology: null,
      status: 'available', condition_note: null, media_count: 0 },
    { item_id: 'i2', holding_id: 'h1', barcode: 'RB-0002', copy_number: '2', enumeration: null, chronology: null,
      status: 'available', condition_note: null, media_count: 2 },
  ],
} as BibHolding];

const NOTES: BibCopyNote[] = [
  { copy_note_id: 'n1', bib_record_id: 'r1', holding_id: null, item_id: 'i2', note_type: 'provenance',
    text: 'Bookplate of a made-up collector.', materials_specified: null, is_private: false, applies_to: 'copy 2',
    display_order: 1 },
  { copy_note_id: 'n2', bib_record_id: 'r1', holding_id: null, item_id: null, note_type: 'acquisition',
    text: 'Bought from Example Books for $400.', materials_specified: null, is_private: true, applies_to: null,
    display_order: 2 },
];

function renderNotes(notes = NOTES, canEdit = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <LibraryCopyNotes orgId="org-1" recordId="r1" notes={notes} holdings={HOLDINGS} canEdit={canEdit} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('LibraryCopyNotes', () => {
  it('lists each note with what it is about and whether it is staff only', async () => {
    const { container } = renderNotes();
    const section = screen.getByRole('group', { name: "Notes about the library's copies" });
    const items = within(section).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('Provenance — copy 2');
    expect(items[0]).toHaveTextContent('Bookplate of a made-up collector.');
    expect(items[0]).not.toHaveTextContent('Staff only');
    expect(items[1]).toHaveTextContent('Source of acquisition');
    expect(items[1]).toHaveTextContent('Staff only');
    expect(screen.getByRole('button', { name: 'Edit provenance note' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove source of acquisition note' })).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('defaults "Staff only" from the kind of note until it is set by hand', () => {
    renderNotes([]);
    expect(screen.queryByLabelText('Kind of note')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Add a note about a copy' }));
    const kind = screen.getByLabelText('Kind of note');
    expect(kind).toHaveFocus();
    const staffOnly = screen.getByLabelText('Staff only') as HTMLInputElement;
    expect(staffOnly.checked).toBe(false); // provenance
    fireEvent.change(kind, { target: { value: 'acquisition' } });
    expect(staffOnly.checked).toBe(true);
    expect(kind).toHaveAccessibleDescription(/Where the library got it/);
    fireEvent.click(staffOnly); // chosen by hand: the kind no longer changes it
    fireEvent.change(kind, { target: { value: 'action' } });
    expect(staffOnly.checked).toBe(false);
  });

  it('adds a note about one copy, with trimmed values', async () => {
    lib.addBibCopyNote.mockResolvedValue({ ...NOTES[0], copy_note_id: 'n3', note_type: 'binding', is_private: false });
    renderNotes([]);
    fireEvent.click(screen.getByRole('button', { name: 'Add a note about a copy' }));
    fireEvent.change(screen.getByLabelText('Kind of note'), { target: { value: 'binding' } });
    const about = screen.getByLabelText('About');
    expect(within(about).getByRole('group', { name: 'Holding 1: Rare Book Room, PR3560 1667' })).toBeInTheDocument();
    fireEvent.change(about, { target: { value: 'i:i2' } });
    fireEvent.change(screen.getByLabelText(/^Note(\s|\*|$)/), { target: { value: '  Contemporary calf.  ' } });
    fireEvent.change(screen.getByLabelText('Which part (optional)'), { target: { value: ' Front board ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add note' }));
    await waitFor(() => expect(lib.addBibCopyNote).toHaveBeenCalledWith('org-1', 'r1', {
      note_type: 'binding', text: 'Contemporary calf.', materials_specified: 'Front board', is_private: false,
      holding_id: null, item_id: 'i2',
    }));
    expect(await screen.findByText('Added a binding note.')).toBeInTheDocument();
    // Done: the form closes, and focus is back on the button.
    expect(screen.queryByLabelText(/^Note(\s|\*|$)/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add a note about a copy' })).toHaveFocus();
  });

  it('closes the form on Cancel, adding nothing', () => {
    renderNotes([]);
    fireEvent.click(screen.getByRole('button', { name: 'Add a note about a copy' }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel adding a note' }));
    expect(screen.queryByLabelText('Kind of note')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add a note about a copy' })).toHaveFocus();
    expect(lib.addBibCopyNote).not.toHaveBeenCalled();
  });

  it('asks for the note before saving', async () => {
    renderNotes([]);
    fireEvent.click(screen.getByRole('button', { name: 'Add a note about a copy' }));
    fireEvent.click(screen.getByRole('button', { name: 'Add note' }));
    const text = screen.getByLabelText(/^Note(\s|\*|$)/);
    expect(await screen.findByText('Enter the note.')).toBeInTheDocument();
    expect(text).toHaveAttribute('aria-invalid', 'true');
    expect(text).toHaveFocus();
    expect(lib.addBibCopyNote).not.toHaveBeenCalled();
  });

  it('edits a note in its own form and returns focus to its Edit button', async () => {
    lib.updateBibCopyNote.mockResolvedValue({ ...NOTES[1], is_private: false });
    renderNotes();
    fireEvent.click(screen.getByRole('button', { name: 'Edit source of acquisition note' }));
    const form = screen.getByRole('form', { name: 'Edit source of acquisition note' });
    expect(within(form).getByLabelText('Kind of note')).toHaveFocus();
    const staffOnly = within(form).getByLabelText('Staff only') as HTMLInputElement;
    expect(staffOnly.checked).toBe(true);
    fireEvent.click(staffOnly);
    fireEvent.change(within(form).getByLabelText('About'), { target: { value: 'h:h1' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save note' }));
    await waitFor(() => expect(lib.updateBibCopyNote).toHaveBeenCalledWith('org-1', 'r1', 'n2', {
      note_type: 'acquisition', text: 'Bought from Example Books for $400.', materials_specified: null,
      is_private: false, holding_id: 'h1', item_id: null,
    }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Edit source of acquisition note' })).toHaveFocus());
  });

  it('removes a note after confirming', async () => {
    lib.deleteBibCopyNote.mockResolvedValue({ message: 'ok' });
    renderNotes();
    fireEvent.click(screen.getByRole('button', { name: 'Remove provenance note' }));
    const dialog = screen.getByRole('dialog', { name: 'Remove provenance note?' });
    expect(dialog).toHaveTextContent('Bookplate of a made-up collector.');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove note' }));
    await waitFor(() => expect(lib.deleteBibCopyNote).toHaveBeenCalledWith('org-1', 'r1', 'n1'));
    await waitFor(() => expect(screen.getByRole('group', { name: "Notes about the library's copies" })).toHaveFocus());
  });

  it('is read-only without edit permission', () => {
    renderNotes(NOTES, false);
    expect(screen.getByText('Bookplate of a made-up collector.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Edit|Remove|Add a note/ })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Kind of note')).not.toBeInTheDocument();
  });
});
