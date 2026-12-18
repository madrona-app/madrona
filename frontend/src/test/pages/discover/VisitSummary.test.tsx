/**
 * The visit summary in the guide: the offer after the first answer, the form
 * with its two separate consents, and erasing from the guide.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { VisitorChatWidget } from '../../../pages/discover/components/VisitorChatWidget';
import { VisitSummaryPrompt } from '../../../pages/discover/components/VisitSummaryPrompt';
import { getVisitStrings } from '../../../lib/i18n/visitStrings';
import { visitorMessagesKey, visitorSessionKey } from '../../../lib/visitorSession';

class MemoryStorage {
  private store = new Map<string, string>();
  getItem(key: string) { return this.store.has(key) ? this.store.get(key)! : null; }
  setItem(key: string, value: string) { this.store.set(key, String(value)); }
  removeItem(key: string) { this.store.delete(key); }
  clear() { this.store.clear(); }
  key(i: number) { return Array.from(this.store.keys())[i] ?? null; }
  get length() { return this.store.size; }
}

const en = getVisitStrings('en');
let fetchMock: ReturnType<typeof vi.fn>;

function respond(status = 200, body: unknown = {}) {
  return Promise.resolve(new Response(JSON.stringify(body), { status }));
}

function requests() {
  return fetchMock.mock.calls.map(([url, init]) => ({
    url: String(url),
    method: init?.method,
    body: init?.body ? JSON.parse(init.body) : undefined,
  }));
}

beforeEach(() => {
  for (const name of ['localStorage', 'sessionStorage'] as const) {
    Object.defineProperty(window, name, { configurable: true, writable: true, value: new MemoryStorage() });
  }
  localStorage.setItem('madrona-visitor-locale', 'en');
  fetchMock = vi.fn(() => respond());
  vi.stubGlobal('fetch', fetchMock);
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('VisitSummaryPrompt', () => {
  function renderPrompt(onSent = vi.fn()) {
    render(<VisitSummaryPrompt orgSlug="museum" strings={en} onClose={vi.fn()} onSent={onSent} />);
    return onSent;
  }

  it('asks for this visit only unless the visitor ticks the box', async () => {
    const onSent = renderPrompt();
    const box = screen.getByRole('checkbox', { name: en.keepPosted });
    expect(box).not.toBeChecked();
    expect(screen.getByText(en.promptPrivacy)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(en.emailLabel), { target: { value: 'a@example.com' } });
    fireEvent.click(screen.getByRole('button', { name: en.send }));

    await screen.findByText(en.sent);
    expect(onSent).toHaveBeenCalled();
    expect(requests()).toEqual([{
      url: '/api/guide/museum/visitor/visit-summary',
      method: 'POST',
      body: { session_id: localStorage.getItem(visitorSessionKey('museum')), email: 'a@example.com', keep_posted: false },
    }]);
  });

  it('sends keep-posted only when ticked', async () => {
    renderPrompt();
    fireEvent.click(screen.getByRole('checkbox', { name: en.keepPosted }));
    fireEvent.change(screen.getByLabelText(en.emailLabel), { target: { value: 'a@example.com' } });
    fireEvent.click(screen.getByRole('button', { name: en.send }));

    await screen.findByText(en.sent);
    expect(requests()[0].body.keep_posted).toBe(true);
  });

  it('refuses a bad address without sending it', () => {
    renderPrompt();
    fireEvent.change(screen.getByLabelText(en.emailLabel), { target: { value: 'not-an-address' } });
    fireEvent.click(screen.getByRole('button', { name: en.send }));

    expect(screen.getByRole('alert')).toHaveTextContent(en.errorEmail);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('says so when asked too often', async () => {
    fetchMock.mockImplementationOnce(() => respond(429));
    renderPrompt();
    fireEvent.change(screen.getByLabelText(en.emailLabel), { target: { value: 'a@example.com' } });
    fireEvent.click(screen.getByRole('button', { name: en.send }));

    expect(await screen.findByRole('alert')).toHaveTextContent(en.errorRateLimit);
  });

  it('speaks the visitor’s language', () => {
    const es = getVisitStrings('es');
    render(<VisitSummaryPrompt orgSlug="museum" strings={es} onClose={vi.fn()} />);
    expect(screen.getByRole('checkbox', { name: es.keepPosted })).toBeInTheDocument();
    expect(screen.getByText(es.promptTitle)).toBeInTheDocument();
  });
});

describe('the summary in the guide', () => {
  function openWithAnswer() {
    sessionStorage.setItem('madrona-visitor-chat-open', '1');
    sessionStorage.setItem(visitorMessagesKey('museum'), JSON.stringify([
      { id: 'u1', role: 'user', content: 'Who painted this?' },
      { id: 'a1', role: 'assistant', content: 'It was painted in 1891.' },
    ]));
    render(<MemoryRouter><VisitorChatWidget orgSlug="museum" /></MemoryRouter>);
  }

  it('offers no summary before the guide has answered', () => {
    sessionStorage.setItem('madrona-visitor-chat-open', '1');
    render(<MemoryRouter><VisitorChatWidget orgSlug="museum" /></MemoryRouter>);
    expect(screen.queryByText(en.offerTitle)).not.toBeInTheDocument();
    // The lasting action is always there.
    expect(screen.getByRole('button', { name: en.emailMyVisit })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: en.yourData })).toHaveAttribute('href', '/c/museum/guide/your-data');
  });

  it('offers a summary after the first answer, and opens the form', () => {
    openWithAnswer();
    expect(screen.getByText(en.offerTitle)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: en.offerYes }));

    expect(screen.getByRole('dialog')).toHaveTextContent(en.promptTitle);
    expect(screen.queryByText(en.offerTitle)).not.toBeInTheDocument();
  });

  it('remembers a "no thanks" for the rest of the visit', () => {
    openWithAnswer();
    fireEvent.click(screen.getByRole('button', { name: en.offerNo }));
    expect(screen.queryByText(en.offerTitle)).not.toBeInTheDocument();
    expect(sessionStorage.getItem('madrona-visit-summary-offer:museum')).toBe('no');
  });

  it('opens the form from "Email me this visit"', () => {
    openWithAnswer();
    fireEvent.click(screen.getByRole('button', { name: en.emailMyVisit }));
    expect(screen.getByRole('dialog')).toHaveTextContent(en.promptTitle);
  });

  it('erases after confirming, and clears the conversation', async () => {
    localStorage.setItem(visitorSessionKey('museum'), 'session-1');
    openWithAnswer();
    expect(screen.getByText('It was painted in 1891.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: en.deleteMyData }));
    expect(screen.getByText(en.deleteConfirm)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: en.deleteYes }));

    expect(await screen.findByRole('status')).toHaveTextContent(en.deleted);
    expect(requests()).toEqual([{
      url: '/api/guide/museum/visitor-data', method: 'DELETE', body: { session_id: 'session-1' },
    }]);
    expect(screen.queryByText('It was painted in 1891.')).not.toBeInTheDocument();
    // A new, unused visitor id; the erased one is gone.
    expect(localStorage.getItem(visitorSessionKey('museum'))).not.toBe('session-1');
  });

  it('keeps the conversation when erasing fails', async () => {
    fetchMock.mockImplementationOnce(() => respond(500));
    localStorage.setItem(visitorSessionKey('museum'), 'session-1');
    openWithAnswer();

    fireEvent.click(screen.getByRole('button', { name: en.deleteMyData }));
    fireEvent.click(screen.getByRole('button', { name: en.deleteYes }));

    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(en.errorGeneric));
    expect(screen.getByText('It was painted in 1891.')).toBeInTheDocument();
    expect(localStorage.getItem(visitorSessionKey('museum'))).toBe('session-1');
  });
});
