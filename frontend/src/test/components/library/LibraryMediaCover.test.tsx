import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { LibraryMedia } from '../../../components/library/LibraryMedia';
import * as libraryApi from '../../../lib/api/library';

vi.mock('../../../components/collections/MediaLibraryLinker', () => ({
  MediaLibraryLinker: ({ title, linkedMedia }: { title: string; linkedMedia: unknown[] }) => (
    <div data-testid="linker">{title}: {linkedMedia.length}</div>
  ),
}));
vi.mock('../../../hooks/useAuth', () => ({ useAuth: () => ({ hasAppAccess: () => true }) }));
vi.mock('../../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../lib/api/library')>();
  return { ...actual, listBibMedia: vi.fn(), findLibraryRecordCover: vi.fn() };
});

const lib = vi.mocked(libraryApi);
const page = (usage: string) => ({ media_id: `m-${usage}`, usage_type: usage, is_primary: false } as never);

function renderMedia(props: Partial<Parameters<typeof LibraryMedia>[0]> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <LibraryMedia orgId="org-1" target={{ kind: 'record', recordId: 'rec-1' }} canEdit title="Covers and pages"
        isbn="0131103628" {...props} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  lib.listBibMedia.mockResolvedValue({ media: [page('title_page')], count: 1 });
});

describe('LibraryMedia: a cover by ISBN', () => {
  it('finds one and shows it', async () => {
    lib.findLibraryRecordCover.mockResolvedValue({ result: 'added', media_id: 'm-cover' });
    renderMedia();
    const button = await screen.findByRole('button', { name: 'Find a cover by ISBN (0131103628)' });
    lib.listBibMedia.mockResolvedValue({ media: [page('title_page'), page('cover')], count: 2 });
    fireEvent.click(button);
    await waitFor(() => expect(lib.findLibraryRecordCover).toHaveBeenCalledWith('org-1', 'rec-1'));
    expect(await screen.findByRole('status')).toHaveTextContent('Found a cover and added it.');
    expect(await screen.findByTestId('linker')).toHaveTextContent('Covers and pages: 2');
    // It has one now.
    expect(screen.queryByRole('button', { name: /Find a cover/ })).not.toBeInTheDocument();
  });

  it.each([
    ['not_found', 'No cover was found for this ISBN.'],
    ['has_cover', 'This record has a cover already.'],
  ] as const)('says when the answer is %s', async (result, said) => {
    lib.findLibraryRecordCover.mockResolvedValue({ result, media_id: null });
    renderMedia();
    fireEvent.click(await screen.findByRole('button', { name: /Find a cover/ }));
    expect(await screen.findByRole('status')).toHaveTextContent(said);
  });

  it('says when it could not look', async () => {
    lib.findLibraryRecordCover.mockRejectedValue(new Error('Open Library could not be reached'));
    renderMedia();
    fireEvent.click(await screen.findByRole('button', { name: /Find a cover/ }));
    expect(await screen.findByRole('status')).toHaveTextContent('No cover could be looked up: Open Library could not be reached');
  });

  it('only for a record that can be edited, has an ISBN and no cover', async () => {
    const { unmount } = renderMedia({ isbn: null });
    await screen.findByTestId('linker');
    expect(screen.queryByRole('button', { name: /Find a cover/ })).not.toBeInTheDocument();
    unmount();
    const readOnly = renderMedia({ canEdit: false });
    await screen.findByTestId('linker');
    expect(screen.queryByRole('button', { name: /Find a cover/ })).not.toBeInTheDocument();
    readOnly.unmount();
    lib.listBibMedia.mockResolvedValue({ media: [page('cover')], count: 1 });
    renderMedia();
    await screen.findByText('Covers and pages: 1');
    expect(screen.queryByRole('button', { name: /Find a cover/ })).not.toBeInTheDocument();
  });

  it('never for a copy', async () => {
    renderMedia({ target: { kind: 'item', itemId: 'item-1' } as never });
    await screen.findByTestId('linker');
    expect(screen.queryByRole('button', { name: /Find a cover/ })).not.toBeInTheDocument();
  });
});
