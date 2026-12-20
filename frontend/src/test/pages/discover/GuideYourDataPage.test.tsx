import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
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

const LINK = '#v=visitor-1&k=key-1';
const OWN_DATA = {
  kept: true,
  keep_posted: true,
  visit_count: 2,
  history_months: 24,
  interests: [
    {
      kind: 'creator', label: 'Claude Monet', record_id: 'person-1', object_count: 2, last_at: '2026-12-01T12:00:00Z',
      objects: [
        { object_id: 'obj-1', object_number: 'A-1', title: 'Harbour at Dusk', how: 'asked', last_at: '2026-12-01T12:00:00Z' },
        { object_id: 'obj-2', object_number: 'A-2', title: null, how: 'scanned', last_at: '2026-11-01T12:00:00Z' },
      ],
    },
    {
      kind: 'subject', label: 'boats', record_id: null, object_count: 1, last_at: '2026-12-01T12:00:00Z',
      objects: [{ object_id: 'obj-1', object_number: 'A-1', title: 'Harbour at Dusk', how: 'asked', last_at: '2026-12-01T12:00:00Z' }],
    },
  ],
};

let ownData: unknown;
let refuse: Record<string, number>;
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
  return fetchMock.mock.calls.map(([url, init]) => ({
    to: String(url).replace('/api/guide/museum/', ''), method: init.method, body: JSON.parse(init.body),
  }));
}

/** Everything but reading what is kept. */
function changes() {
  return requests().filter((r) => r.to !== 'visitor/own-data');
}

beforeEach(() => {
  for (const name of ['localStorage', 'sessionStorage'] as const) {
    Object.defineProperty(window, name, { configurable: true, writable: true, value: new MemoryStorage() });
  }
  vi.mocked(api.getDiscoverInfo).mockResolvedValue({ organization_name: 'Harbour Museum' } as never);
  ownData = OWN_DATA;
  refuse = {};
  fetchMock = vi.fn((url: string) => {
    const path = String(url).replace('/api/guide/museum/', '');
    const status = refuse[path] ?? 200;
    const body = status !== 200 ? {} : path === 'visitor/own-data' ? ownData : { done: true };
    return Promise.resolve(new Response(JSON.stringify(body), { status }));
  });
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = '';
});

describe('GuideYourDataPage', () => {
  it('shows what is kept, where it came from and who can see it', async () => {
    renderPage(LINK);
    expect(await screen.findByText('Your data at Harbour Museum')).toBeInTheDocument();

    const monet = (await screen.findByText('Claude Monet')).closest('li')!;
    expect(monet).toHaveTextContent('Harbour at Dusk (asked about) · A-2 (scanned)');
    expect(within(monet).getByRole('link', { name: 'Harbour at Dusk' })).toHaveAttribute('href', '/c/museum/objects/obj-1');
    expect(screen.getByText('Artists and makers')).toBeInTheDocument();
    expect(screen.getByText(/staff can see this list with your email address/)).toBeInTheDocument();
    expect(screen.getByText(/deleted after 24 months without a visit/)).toBeInTheDocument();
  });

  it('only reads until the visitor chooses, and keeps the key out of the address', async () => {
    renderPage(LINK);
    await screen.findByText('Claude Monet');
    expect(requests()).toEqual([
      { to: 'visitor/own-data', method: 'POST', body: { visitor_id: 'visitor-1', key: 'key-1' } },
    ]);
  });

  it('stops emails, after which staff no longer see the list', async () => {
    renderPage(LINK);
    await screen.findByText('Claude Monet');
    fireEvent.click(screen.getByRole('button', { name: 'Stop emails' }));

    expect(await screen.findByRole('status')).toHaveTextContent("You won't get any more emails");
    expect(changes()).toEqual([
      { to: 'visitor/stop-emails', method: 'POST', body: { visitor_id: 'visitor-1', key: 'key-1' } },
    ]);
    expect(screen.getByText(/staff can’t see this list/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stop emails' })).not.toBeInTheDocument();
  });

  it('erases only after confirming, and forgets the visitor here too', async () => {
    localStorage.setItem(visitorSessionKey('museum'), 'session-1');
    renderPage(LINK);
    await screen.findByText('Claude Monet');

    fireEvent.click(screen.getByRole('button', { name: 'Delete everything' }));
    expect(changes()).toEqual([]);
    expect(screen.getByText(/can't be undone/)).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: 'Delete everything' })[0]);

    expect(await screen.findByRole('status')).toHaveTextContent('Everything from your visits has been deleted');
    expect(changes()).toEqual([
      { to: 'visitor/erase', method: 'POST', body: { visitor_id: 'visitor-1', key: 'key-1' } },
    ]);
    expect(localStorage.getItem(visitorSessionKey('museum'))).toBeNull();
    expect(screen.queryByText('Claude Monet')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stop emails' })).not.toBeInTheDocument();
  });

  it('opened from the guide, uses the visitor this browser knows', async () => {
    localStorage.setItem(visitorSessionKey('museum'), 'session-1');
    renderPage('');
    await screen.findByText('Claude Monet');
    fireEvent.click(screen.getByRole('button', { name: 'Stop emails' }));
    await screen.findByRole('status');
    fireEvent.click(screen.getByRole('button', { name: 'Delete everything' }));
    fireEvent.click(screen.getAllByRole('button', { name: 'Delete everything' })[0]);
    await waitFor(() => expect(localStorage.getItem(visitorSessionKey('museum'))).toBeNull());

    expect(requests()).toEqual([
      { to: 'visitor/own-data', method: 'POST', body: { session_id: 'session-1' } },
      { to: 'visitor/stop-emails', method: 'POST', body: { session_id: 'session-1' } },
      { to: 'visitor-data', method: 'DELETE', body: { session_id: 'session-1' } },
    ]);
  });

  it('an anonymous visitor is told staff cannot see them, with no emails to stop', async () => {
    localStorage.setItem(visitorSessionKey('museum'), 'session-1');
    ownData = { ...OWN_DATA, keep_posted: false, interests: [] };
    renderPage('');
    expect(await screen.findByText(/staff can’t see this list/)).toBeInTheDocument();
    expect(screen.getByText('Nothing yet.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stop emails' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Delete everything' })).toBeEnabled();
  });

  it('says when nothing is kept', async () => {
    localStorage.setItem(visitorSessionKey('museum'), 'session-1');
    ownData = { ...OWN_DATA, kept: false, keep_posted: false, interests: [] };
    renderPage('');
    expect(await screen.findByRole('status')).toHaveTextContent('Nothing from your visits is kept.');
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('says when the link is not valid', async () => {
    refuse['visitor/own-data'] = 403;
    renderPage('#v=visitor-1&k=forged');
    expect(await screen.findByRole('status')).toHaveTextContent("This link isn't valid");
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('says when the link is incomplete, whoever this browser knows', () => {
    localStorage.setItem(visitorSessionKey('museum'), 'session-1');
    renderPage('#v=visitor-1');
    expect(screen.getByRole('status')).toHaveTextContent("This link isn't valid");
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('can still delete when the list will not load', async () => {
    refuse['visitor/own-data'] = 500;
    renderPage(LINK);
    expect(await screen.findByText(/couldn’t load what is kept/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Stop emails' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Delete everything' })).toBeEnabled();
  });

  it('works without the museum’s public site, with nothing to link to', async () => {
    vi.mocked(api.getDiscoverInfo).mockRejectedValue(new Error('404'));
    renderPage(LINK);
    await screen.findByText('Claude Monet');
    expect(screen.getByText('Your data at this museum')).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Stop emails' })).toBeEnabled();
  });

  it('speaks the language chosen in the guide', async () => {
    localStorage.setItem('madrona-visitor-locale', 'fr');
    renderPage(LINK);
    expect(await screen.findByText('Artistes et créateurs')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tout supprimer' })).toBeInTheDocument();
  });
});
