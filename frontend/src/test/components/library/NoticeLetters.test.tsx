import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import NoticeLetters from '../../../components/library/NoticeLetters';
import * as libraryApi from '../../../lib/api/library';
import { checkA11y } from '../../a11y';
import type { LibraryNoticeLetter } from '../../../lib/api/library';

vi.mock('../../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../lib/api/library')>();
  return { ...actual, getLibraryNoticeLetters: vi.fn(), printLibraryNoticeLetters: vi.fn() };
});

const lib = vi.mocked(libraryApi);
const letter = (patron: string, extra: Partial<LibraryNoticeLetter> = {}): LibraryNoticeLetter => ({
  batch_id: `b-${patron}`, kind: 'overdue', kind_label: 'Overdue', patron_id: `p-${patron}`, patron,
  card_number: `C-${patron}`, has_address: true, items: 2, printed_at: null, ...extra,
});

function renderLetters(canPrint = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}><NoticeLetters orgId="org-1" canPrint={canPrint} /></QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  lib.getLibraryNoticeLetters.mockResolvedValue({
    waiting: [letter('Ada Okafor'), letter('Ben Lund', { kind: 'hold_ready', kind_label: 'Ready to collect', has_address: false, items: 1 })],
    printed: [letter('Cy Cruz', { printed_at: '2026-12-02T15:00:00Z' })],
  });
  Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:letters'), revokeObjectURL: vi.fn() });
});

describe('NoticeLetters', () => {
  it('lists the letters waiting and prints them all', async () => {
    lib.printLibraryNoticeLetters.mockResolvedValue({ blob: new Blob(['%PDF']), filename: 'notices-2026-12-03.pdf' });
    const { container } = renderLetters();
    const section = await screen.findByRole('region', { name: 'Letters to print' });
    expect(within(section).getByText('Ada Okafor')).toBeInTheDocument();
    expect(within(section).getByText('None: give it at the desk')).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.change(within(section).getByLabelText('Paper'), { target: { value: 'a4' } });
    fireEvent.click(within(section).getByRole('button', { name: 'Print 2 letters (PDF)' }));
    await waitFor(() => expect(lib.printLibraryNoticeLetters).toHaveBeenCalledWith('org-1', { page: 'a4' }));
    expect(await within(section).findByText(/Downloaded notices-2026-12-03\.pdf\. Print it, fold each letter/)).toBeInTheDocument();
  });

  it('prints one again', async () => {
    lib.printLibraryNoticeLetters.mockResolvedValue({ blob: new Blob(['%PDF']), filename: 'notices.pdf' });
    renderLetters();
    const section = await screen.findByRole('region', { name: 'Letters to print' });
    fireEvent.click(within(section).getByText('Printed lately (1)'));
    fireEvent.click(within(section).getByRole('button', { name: 'Print again: Cy Cruz, Overdue' }));
    await waitFor(() => expect(lib.printLibraryNoticeLetters).toHaveBeenCalledWith('org-1', { page: 'letter', batch_ids: ['b-Cy Cruz'] }));
  });

  it('says when they could not be made, and only lists them for those who may not print', async () => {
    lib.printLibraryNoticeLetters.mockRejectedValue(new Error('There are no letters to print.'));
    const { unmount } = renderLetters();
    const section = await screen.findByRole('region', { name: 'Letters to print' });
    fireEvent.click(within(section).getByRole('button', { name: /Print 2 letters/ }));
    expect(await within(section).findByRole('alert')).toHaveTextContent('The letters could not be made: There are no letters to print.');
    unmount();
    renderLetters(false);
    const readOnly = await screen.findByRole('region', { name: 'Letters to print' });
    expect(within(readOnly).getByText('Ada Okafor')).toBeInTheDocument();
    expect(within(readOnly).queryByRole('button', { name: /Print/ })).not.toBeInTheDocument();
  });

  it('nothing to print, and nothing at all', async () => {
    lib.getLibraryNoticeLetters.mockResolvedValue({ waiting: [], printed: [letter('Cy Cruz', { printed_at: '2026-12-02T15:00:00Z' })] });
    const { unmount } = renderLetters();
    expect(await screen.findByText('Every letter has been printed.')).toBeInTheDocument();
    unmount();
    lib.getLibraryNoticeLetters.mockResolvedValue({ waiting: [], printed: [] });
    const { container } = renderLetters();
    await waitFor(() => expect(lib.getLibraryNoticeLetters).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
