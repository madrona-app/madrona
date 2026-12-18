import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import {
  askForVisitSummary,
  eraseVisitorData,
  GuideRequestError,
  recordObjectLooked,
  summaryOfferKey,
  visitorConversationAboutKey,
  visitorConversationKey,
  visitorMessagesKey,
  visitorSessionKey,
} from '../../lib/visitorSession';

// Web Storage, in memory: the test environment has none of its own.
class MemoryStorage {
  private store = new Map<string, string>();
  getItem(key: string) { return this.store.has(key) ? this.store.get(key)! : null; }
  setItem(key: string, value: string) { this.store.set(key, String(value)); }
  removeItem(key: string) { this.store.delete(key); }
  clear() { this.store.clear(); }
  key(i: number) { return Array.from(this.store.keys())[i] ?? null; }
  get length() { return this.store.size; }
}

function ok(body: unknown = {}) {
  return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
}

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  for (const name of ['localStorage', 'sessionStorage'] as const) {
    Object.defineProperty(window, name, { configurable: true, writable: true, value: new MemoryStorage() });
  }
  fetchMock = vi.fn(() => ok());
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function sent(i = 0) {
  const [url, init] = fetchMock.mock.calls[i];
  return { url: String(url), method: init.method, body: JSON.parse(init.body) };
}

describe('recordObjectLooked', () => {
  it('records an object once per tab session, under this browser’s visitor', () => {
    recordObjectLooked('museum', 'obj-1', 'object_view');
    recordObjectLooked('museum', 'obj-1', 'object_view');
    recordObjectLooked('museum', 'obj-1', 'qr_scan');

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const { url, body } = sent();
    expect(url).toBe('/api/guide/museum/visitor/interaction');
    expect(body).toEqual({
      session_id: localStorage.getItem(visitorSessionKey('museum')),
      interaction_type: 'object_view',
      entity_type: 'collection_object',
      entity_id: 'obj-1',
    });
  });

  it('starts a visitor on a first scan, and says it was a scan', () => {
    expect(localStorage.getItem(visitorSessionKey('museum'))).toBeNull();

    recordObjectLooked('museum', 'obj-2', 'qr_scan');

    expect(localStorage.getItem(visitorSessionKey('museum'))).toBeTruthy();
    expect(sent().body).toMatchObject({ interaction_type: 'qr_scan', source: 'qr_scan' });
  });
});

describe('askForVisitSummary', () => {
  it('sends the address and the separate keep-posted choice', async () => {
    await askForVisitSummary('museum', 'a@example.com', false);
    await askForVisitSummary('museum', 'a@example.com', true);

    const id = localStorage.getItem(visitorSessionKey('museum'));
    expect(sent(0)).toEqual({
      url: '/api/guide/museum/visitor/visit-summary',
      method: 'POST',
      body: { session_id: id, email: 'a@example.com', keep_posted: false },
    });
    expect(sent(1).body.keep_posted).toBe(true);
  });

  it('reports the status of a refusal', async () => {
    fetchMock.mockImplementationOnce(() => Promise.resolve(new Response('{}', { status: 429 })));
    await expect(askForVisitSummary('museum', 'a@example.com', false)).rejects.toMatchObject({ status: 429 });
    await expect(Promise.reject(new GuideRequestError(400))).rejects.toBeInstanceOf(GuideRequestError);
  });
});

describe('eraseVisitorData', () => {
  it('erases on the server, then forgets this museum’s visitor here', async () => {
    localStorage.setItem(visitorSessionKey('museum'), 'session-1');
    localStorage.setItem(visitorSessionKey('other'), 'session-2');
    sessionStorage.setItem(visitorConversationKey('museum'), 'conv');
    sessionStorage.setItem(visitorConversationAboutKey('museum'), 'obj-1');
    sessionStorage.setItem(visitorMessagesKey('museum'), '[]');
    sessionStorage.setItem(summaryOfferKey('museum'), 'no');
    sessionStorage.setItem('madrona-object-logged:museum:obj-1', '1');
    sessionStorage.setItem('madrona-object-logged:other:obj-1', '1');

    await eraseVisitorData('museum');

    expect(sent()).toEqual({
      url: '/api/guide/museum/visitor-data',
      method: 'DELETE',
      body: { session_id: 'session-1' },
    });
    expect(localStorage.getItem(visitorSessionKey('museum'))).toBeNull();
    expect(sessionStorage.getItem(visitorConversationKey('museum'))).toBeNull();
    expect(sessionStorage.getItem(visitorConversationAboutKey('museum'))).toBeNull();
    expect(sessionStorage.getItem(visitorMessagesKey('museum'))).toBeNull();
    expect(sessionStorage.getItem(summaryOfferKey('museum'))).toBeNull();
    expect(sessionStorage.getItem('madrona-object-logged:museum:obj-1')).toBeNull();
    // Another museum's visitor is left alone.
    expect(localStorage.getItem(visitorSessionKey('other'))).toBe('session-2');
    expect(sessionStorage.getItem('madrona-object-logged:other:obj-1')).toBe('1');
  });

  it('keeps everything here when the server refuses', async () => {
    localStorage.setItem(visitorSessionKey('museum'), 'session-1');
    fetchMock.mockImplementationOnce(() => Promise.resolve(new Response('{}', { status: 500 })));

    await expect(eraseVisitorData('museum')).rejects.toBeInstanceOf(GuideRequestError);
    expect(localStorage.getItem(visitorSessionKey('museum'))).toBe('session-1');
  });
});
