import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { GuideYourDataPage } from '../../../pages/discover/GuideYourDataPage';
import * as api from '../../../lib/api';
import { visitorSessionKey } from '../../../lib/visitorSession';

vi.mock('../../../lib/api', () => ({ getDiscoverInfo: vi.fn() }));

class MemoryStorage {
  private store = new Map<string, string>();
  getItem(key: string) { return this.store.has(key) ? this.store.get(key)! : null; }
  setItem(key: string, value: string) { this.store.set(key, String(value)); }
  removeItem(key: string) { this.store.delete(key); }
  clear() { this.store.clear(); }
  key(i: number) { return Array.from(this.store.keys())[i] ?? null; }
  get length() { return this.store.size; }
}

let fetchMock: ReturnType<typeof vi.fn>;

function renderPage(hash: string) {
  window.location.hash = hash;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/c/museum/guide/your-data']}>
        <Routes>
          <Route path="/c/:orgSlug/guide/your-data" element={<GuideYourDataPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function requests() {
  return fetchMock.mock.calls.map(([url, init]) => ({ url: String(url), body: JSON.parse(init.body) }));
}

beforeEach(() => {
  for (const name of ['localStorage', 'sessionStorage'] as const) {
    Object.defineProperty(window, name, { configurable: true, writable: true, value: new MemoryStorage() });
  }
  vi.mocked(api.getDiscoverInfo).mockResolvedValue({ organization_name: 'Harbour Museum' } as never);
  fetchMock = vi.fn(() => Promise.resolve(new Response('{"done":true}', { status: 200 })));
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = '';
});

describe('GuideYourDataPage', () => {
  it('does nothing until the visitor chooses', async () => {
    renderPage('#v=visitor-1&k=key-1');
    expect(await screen.findByText('Your data at Harbour Museum')).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('stops emails', async () => {
    renderPage('#v=visitor-1&k=key-1');
    fireEvent.click(screen.getByRole('button', { name: 'Stop emails' }));

    expect(await screen.findByRole('status')).toHaveTextContent("You won't get any more emails");
    expect(requests()).toEqual([{
      url: '/api/guide/museum/visitor/stop-emails', body: { visitor_id: 'visitor-1', key: 'key-1' },
    }]);
  });

  it('erases only after confirming, and forgets the visitor here too', async () => {
    localStorage.setItem(visitorSessionKey('museum'), 'session-1');
    renderPage('#v=visitor-1&k=key-1');

    fireEvent.click(screen.getByRole('button', { name: 'Delete everything' }));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByText(/can't be undone/)).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: 'Delete everything' })[0]);

    expect(await screen.findByRole('status')).toHaveTextContent('Everything from your visits has been deleted');
    expect(requests()).toEqual([{
      url: '/api/guide/museum/visitor/erase', body: { visitor_id: 'visitor-1', key: 'key-1' },
    }]);
    expect(localStorage.getItem(visitorSessionKey('museum'))).toBeNull();
    expect(screen.queryByRole('button', { name: 'Stop emails' })).not.toBeInTheDocument();
  });

  it('says when the link is not valid', async () => {
    fetchMock.mockImplementationOnce(() => Promise.resolve(new Response('{}', { status: 403 })));
    renderPage('#v=visitor-1&k=forged');
    fireEvent.click(screen.getByRole('button', { name: 'Stop emails' }));
    expect(await screen.findByRole('status')).toHaveTextContent("This link isn't valid");
  });

  it('says when the link is incomplete, and offers nothing', () => {
    renderPage('');
    expect(screen.getByRole('status')).toHaveTextContent("This link isn't valid");
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('works without the museum’s public site', async () => {
    vi.mocked(api.getDiscoverInfo).mockRejectedValue(new Error('404'));
    renderPage('#v=visitor-1&k=key-1');
    await waitFor(() => expect(api.getDiscoverInfo).toHaveBeenCalled());
    expect(await screen.findByText('Your data at this museum')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Stop emails' })).toBeEnabled();
  });
});
