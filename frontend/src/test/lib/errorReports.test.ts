/**
 * No patron data goes to an error-reporting service (lib/sentry.ts).
 *
 * The SDK is started with the app's own options and a transport that keeps
 * what would have been sent. Each test plants a patron's details where the
 * page would hold them (the address, a clicked button's label, the console,
 * a logged message, an error's message, the scope) and checks that none of
 * it arrives. The values are made at run time, so the lines of code a report
 * may carry cannot contain them.
 */
import * as Sentry from '@sentry/react';
import type { Breadcrumb, Event } from '@sentry/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Logger } from '../../lib/logger';
import { FILTERED, pathOf, scrubBreadcrumb, scrubEvent, sentryOptions } from '../../lib/sentry';

type Sent = unknown[];

function plant() {
  const tag = Math.random().toString(36).slice(2, 10);
  return {
    name: `Agatha Plant${tag}`,
    email: `agatha.${tag}@example.org`,
    card: `2${tag.replace(/\D/g, '7')}77`,
    query: `q${tag}search`,
  };
}

function leaks(text: string, planted: Record<string, string>): string[] {
  return Object.values(planted).filter((value) => text.includes(value));
}

describe('error reports from the browser', () => {
  let sent: Sent;
  let planted: ReturnType<typeof plant>;

  beforeEach(() => {
    sent = [];
    planted = plant();
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(console, 'log').mockImplementation(() => {});
    Sentry.init({
      ...sentryOptions(),
      dsn: 'https://key@errors.example.invalid/1',
      environment: 'test',
      transport: () => ({
        send: async (envelope) => {
          sent.push(envelope);
          return {};
        },
        flush: async () => true,
      }),
    });
  });

  afterEach(async () => {
    await Sentry.close();
    window.history.replaceState(null, '', '/');
    vi.restoreAllMocks();
  });

  it('reports what went wrong and where, and nothing of the patron', async () => {
    window.history.pushState(null, '', `/library/patrons/${planted.card}?q=${encodeURIComponent(planted.query)}`);
    Sentry.setUser({ id: 'staff-1', email: planted.email, username: planted.name });
    Sentry.setExtra('patron', planted);
    Sentry.setContext('patron', { name: planted.name });
    Sentry.setTag('patron', planted.name);

    const button = document.createElement('button');
    button.setAttribute('aria-label', `Renew loans for ${planted.name}`);
    button.title = planted.email;
    document.body.append(button);
    button.click();
    button.remove();
    console.log('patron', planted.name, planted.email);

    const log = new Logger({ minLevel: 'debug' });
    log.warn(`No card on file for ${planted.name}`, { email: planted.email });
    log.error(`Query failed [patrons,${planted.query}]`, new RangeError(`Card ${planted.card} expired for ${planted.name}`));
    function renewLoans(): never {
      throw new TypeError(`Cannot renew for ${planted.email}`);
    }
    try {
      renewLoans();
    } catch (error) {
      Sentry.captureException(error);
    }
    await Sentry.flush();

    const text = JSON.stringify(sent);
    expect(leaks(text, planted)).toEqual([]);

    const events = sent
      .flatMap((envelope) => (envelope as [unknown, [unknown, unknown][]])[1])
      .map(([, payload]) => payload as Event);
    expect(events).toHaveLength(3);

    const thrown = events.find((e) => e.exception?.values?.[0]?.type === 'TypeError');
    expect(thrown?.exception?.values?.[0]?.value).toBe(FILTERED);
    expect(thrown?.exception?.values?.[0]?.stacktrace?.frames?.some((f) => f.function?.includes('renewLoans'))).toBe(true);
    expect(thrown?.request).toEqual({ url: '/library/patrons/:id' });
    expect(thrown?.user).toEqual({ id: 'staff-1' });
    expect(thrown?.extra).toBeUndefined();

    const warned = events.find((e) => e.level === 'warning');
    expect(warned?.message).toBe(FILTERED);
    // Sent without its text, the warning still says where it was logged.
    expect(warned?.exception?.values?.[0]?.stacktrace?.frames?.length ?? warned?.threads?.values?.[0]?.stacktrace?.frames?.length).toBeGreaterThan(0);

    const crumbs = (thrown?.breadcrumbs ?? []) as Breadcrumb[];
    expect(crumbs.some((c) => c.category === 'ui.click')).toBe(true);
    for (const crumb of crumbs) {
      expect(crumb.message).toBeUndefined();
    }
  });

  it('keeps the browser\'s own messages about code', () => {
    const event = scrubEvent({
      exception: { values: [
        { type: 'TypeError', value: "Cannot read properties of undefined (reading 'title')" },
        { type: 'TypeError', value: 'Failed to fetch (library.example.org)' },
        { type: 'SyntaxError', value: `Unexpected token 'A', "Agatha" is not valid JSON` },
        { type: 'TypeError', value: 'URL constructor: agatha is not a valid URL.' },
      ] },
    });
    expect(event?.exception?.values?.map((v) => v.value)).toEqual([
      "Cannot read properties of undefined (reading 'title')",
      'Failed to fetch (library.example.org)',
      FILTERED,
      FILTERED,
    ]);
  });

  it('reduces every address to a path of words', () => {
    expect(pathOf('https://library.example.org/library/patrons/3f2a9c1e-0000-4000-8000-000000000000/loans?q=smith#top'))
      .toBe('/library/patrons/:id/loans');
    expect(pathOf('/api/library/items/31234000123456')).toBe('/api/library/items/:id');
    expect(pathOf('/share/collection/AbCdEf_123-xyz')).toBe('/share/collection/:id');
    expect(pathOf('/library/search/agatha.plant@example.org')).toBe('/library/search/:id');
    expect(pathOf(undefined)).toBeUndefined();
  });

  it('keeps a request\'s method, path and status, and a page change\'s paths', () => {
    expect(scrubBreadcrumb({
      category: 'fetch', type: 'http', message: planted.name,
      data: { method: 'GET', url: `/api/library/patrons?q=${planted.query}`, status_code: 200, request_body_size: 10 },
    })).toEqual({ category: 'fetch', type: 'http', data: { method: 'GET', url: '/api/library/patrons', status_code: 200 } });
    expect(scrubBreadcrumb({
      category: 'navigation', data: { from: `/library/search?q=${planted.query}`, to: `/library/patrons/${planted.card}` },
    })).toEqual({ category: 'navigation', data: { from: '/library/search', to: '/library/patrons/:id' } });
  });

  it('never fails open', () => {
    expect(scrubEvent(null as unknown as Event)).toBeNull();
    expect(scrubBreadcrumb(null as unknown as Breadcrumb)).toBeNull();
  });
});
