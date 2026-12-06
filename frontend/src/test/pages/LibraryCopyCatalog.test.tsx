import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryCopyCatalogPage from '../../pages/library/LibraryCopyCatalogPage';
import * as libraryApi from '../../lib/api/library';
import { ApiError } from '../../lib/apiClient';
import { checkA11y } from '../a11y';
import type { CopyCatalogCandidate } from '../../lib/api/library';

vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getCopyCatalogSources: vi.fn(),
    searchCopyCatalog: vi.fn(),
    addCopiedRecord: vi.fn(),
  };
});

const lib = vi.mocked(libraryApi);

const SOURCES = {
  sources: [
    { key: 'loc', label: 'Library of Congress', note: null },
    { key: 'openlibrary', label: 'Open Library', note: 'A short record built from Open Library data.' },
  ],
};

const CANDIDATE: CopyCatalogCandidate = {
  source: 'loc', source_label: 'Library of Congress',
  title: 'A made-up book', subtitle: 'with a subtitle', statement_of_responsibility: 'Ann Writer',
  edition: '2nd ed.', place: 'New York', publisher: 'Example Press', date_display: '2001', extent: '312 pages',
  record_type: 'book', language: 'English', isbn: '9780000000002', lccn: '2001000002', oclc_number: null,
  call_number: 'QA1 .W7 2001', names: [{ heading: 'Writer, Ann', role: 'author' }], subjects: ['Examples'],
  notes: ["Left out Library of Congress's own fields: 852, 906."], existing: [],
  fields: [
    { tag: '008', indicators: null, text: '010101s2001    nyu' },
    { tag: '245', indicators: '10', text: '$a A made-up book / $c Ann Writer.' },
  ],
  marc: { leader: '00000cam a2200000 i 4500', fields: [] },
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/copy']}>
        <Routes>
          <Route path="/organizations/:orgId/library/copy" element={<LibraryCopyCatalogPage />} />
          <Route path="/organizations/:orgId/library/:recordId" element={<p>Record page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function search(value: string) {
  fireEvent.change(await screen.findByLabelText('ISBN'), { target: { value } });
  fireEvent.click(screen.getByRole('button', { name: 'Search' }));
}

beforeEach(() => {
  vi.clearAllMocks();
  lib.getCopyCatalogSources.mockResolvedValue(SOURCES);
});

describe('LibraryCopyCatalogPage', () => {
  it('asks for an ISBN before searching', async () => {
    renderPage();
    await screen.findByText(/in Library of Congress and Open Library/);
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Enter an ISBN.');
    expect(screen.getByLabelText('ISBN')).toHaveFocus();
    expect(lib.searchCopyCatalog).not.toHaveBeenCalled();
  });

  it('searches each catalog on its own and shows what each found', async () => {
    lib.searchCopyCatalog.mockImplementation(async (_org, source) => {
      if (source === 'openlibrary') throw new Error('Open Library did not answer within 15 seconds.');
      return { source, source_label: 'Library of Congress', query: { isbn: '9780000000002' }, candidates: [CANDIDATE] };
    });
    const { container } = renderPage();
    await search('978-0-00-000000-2');
    await waitFor(() => expect(lib.searchCopyCatalog).toHaveBeenCalledTimes(2));
    expect(lib.searchCopyCatalog).toHaveBeenCalledWith('org-1', 'loc', 'isbn', '978-0-00-000000-2');
    expect(lib.searchCopyCatalog).toHaveBeenCalledWith('org-1', 'openlibrary', 'isbn', '978-0-00-000000-2');

    const results = screen.getByRole('heading', { level: 2, name: 'Records for ISBN 978-0-00-000000-2' });
    await waitFor(() => expect(results).toHaveFocus());
    const loc = screen.getByRole('region', { name: 'Library of Congress' });
    const card = await within(loc).findByRole('article', { name: 'A made-up book: with a subtitle' });
    expect(within(card).getByText('New York: Example Press, 2001')).toBeInTheDocument();
    expect(within(card).getByText('Writer, Ann (author)')).toBeInTheDocument();
    expect(within(card).getByText("Left out Library of Congress's own fields: 852, 906.")).toBeInTheDocument();
    expect(within(card).getByRole('table', { name: 'MARC fields of A made-up book' })).toBeInTheDocument();
    // Each result's controls say which record they are for.
    expect(within(card).getByText('MARC record').closest('summary')).toHaveAttribute('aria-label', 'MARC record: A made-up book');
    expect(within(card).getByRole('button', { name: 'Add to the catalog: A made-up book' })).toBeInTheDocument();
    const ol = screen.getByRole('region', { name: 'Open Library' });
    expect(await within(ol).findByText('Open Library did not answer within 15 seconds.')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(
      'Library of Congress: 1 record. Open Library: the search failed.',
    ));
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('adds the chosen record and opens it', async () => {
    lib.searchCopyCatalog.mockResolvedValue({
      source: 'loc', source_label: 'Library of Congress', query: { isbn: '9780000000002' }, candidates: [CANDIDATE],
    });
    lib.addCopiedRecord.mockResolvedValue({
      bib_record_id: 'r-9', title: 'A made-up book', names_added: 0, names_matched: 1,
      subjects_added: 1, subjects_matched: 0, warnings: [],
    });
    renderPage();
    await search('9780000000002');
    const card = (await screen.findAllByRole('article', { name: 'A made-up book: with a subtitle' }))[0];
    fireEvent.click(within(card).getByRole('button', { name: 'Add to the catalog: A made-up book' }));
    await waitFor(() => expect(lib.addCopiedRecord).toHaveBeenCalledWith('org-1', CANDIDATE.marc, false));
    expect(await screen.findByText('Record page')).toBeInTheDocument();
  });

  it('warns about a record the library may already have and asks to add it anyway', async () => {
    const dup = { ...CANDIDATE, existing: [{ bib_record_id: 'r-1', title: 'Mine already', matched_on: 'ISBN' }] };
    lib.searchCopyCatalog.mockResolvedValue({
      source: 'loc', source_label: 'Library of Congress', query: { isbn: '9780000000002' }, candidates: [dup],
    });
    lib.addCopiedRecord.mockResolvedValue({
      bib_record_id: 'r-9', title: 'A made-up book', names_added: 0, names_matched: 0,
      subjects_added: 0, subjects_matched: 0, warnings: [],
    });
    renderPage();
    await search('9780000000002');
    const card = (await screen.findAllByRole('article', { name: 'A made-up book: with a subtitle' }))[0];
    expect(within(card).getByRole('link', { name: 'Mine already' })).toHaveAttribute('href', '/organizations/org-1/library/r-1');
    const button = within(card).getByRole('button', { name: 'Add it anyway: A made-up book' });
    expect(button).toHaveAccessibleDescription(/The library may already have this/);
    fireEvent.click(button);
    await waitFor(() => expect(lib.addCopiedRecord).toHaveBeenCalledWith('org-1', dup.marc, true));
  });

  it('a duplicate found only when adding is shown, and can then be added anyway', async () => {
    lib.searchCopyCatalog.mockResolvedValue({
      source: 'loc', source_label: 'Library of Congress', query: { isbn: '9780000000002' }, candidates: [CANDIDATE],
    });
    lib.addCopiedRecord.mockRejectedValueOnce(
      new ApiError('The library already has “Mine already” with the same ISBN.', 409, 'duplicate'),
    );
    renderPage();
    await search('9780000000002');
    const card = (await screen.findAllByRole('article', { name: 'A made-up book: with a subtitle' }))[0];
    fireEvent.click(within(card).getByRole('button', { name: 'Add to the catalog: A made-up book' }));
    expect(await within(card).findByRole('alert')).toHaveTextContent('already has “Mine already”');
    expect(within(card).getByRole('button', { name: 'Add it anyway: A made-up book' })).toBeInTheDocument();
  });

  it('searches by LCCN', async () => {
    lib.searchCopyCatalog.mockResolvedValue({
      source: 'loc', source_label: 'Library of Congress', query: { lccn: '2001000002' }, candidates: [],
    });
    renderPage();
    fireEvent.click(await screen.findByRole('radio', { name: 'By LCCN' }));
    expect(screen.getByLabelText('LCCN')).toHaveAccessibleDescription(/As printed/);
    fireEvent.change(screen.getByLabelText('LCCN'), { target: { value: '2001-2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    await waitFor(() => expect(lib.searchCopyCatalog).toHaveBeenCalledWith('org-1', 'loc', 'lccn', '2001-2'));
    const loc = screen.getByRole('region', { name: 'Library of Congress' });
    expect(await within(loc).findByText('No record with that LCCN.')).toBeInTheDocument();
  });

  it('says when copy cataloging is turned off', async () => {
    lib.getCopyCatalogSources.mockResolvedValue({ sources: [] });
    renderPage();
    expect(await screen.findByText(/Copy cataloging is turned off on this server/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'catalog a record by hand' })).toHaveAttribute('href', '/organizations/org-1/library/create');
    expect(screen.queryByRole('button', { name: 'Search' })).not.toBeInTheDocument();
  });
});
