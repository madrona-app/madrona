import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { errorReporting, reportError, resetErrorReporting, shouldReport } from '../../lib/errorLog';
import { ApiError } from '../../lib/apiClient';
import { logger } from '../../lib/logger';

/** What the browser sends to Madrona's own error log. */
describe('error log reporter', () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    resetErrorReporting();
    errorReporting.enabled = true;
    fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal('fetch', fetchMock);
    window.history.replaceState(null, '', '/library/patrons/123?q=smith');
  });

  afterEach(() => {
    errorReporting.enabled = false;
    vi.unstubAllGlobals();
    resetErrorReporting();
  });

  function sent() {
    return fetchMock.mock.calls.map(([url, init]) => ({ url, init, body: JSON.parse(init.body) }));
  }

  it('sends the error and the page without its query string', () => {
    const error = new TypeError("Cannot read properties of undefined (reading 'due')");
    reportError(error);

    const [{ url, init, body }] = sent();
    expect(url).toBe('/api/errors/report');
    expect(init).toMatchObject({ method: 'POST', credentials: 'include', keepalive: true });
    expect(body).toMatchObject({
      kind: 'TypeError',
      message: "Cannot read properties of undefined (reading 'due')",
      path: '/library/patrons/123',
    });
    expect(body.stack).toContain('TypeError');
  });

  it("leaves out what the server keeps already, and a lost connection", () => {
    const aborted = new Error('The operation was aborted.');
    aborted.name = 'AbortError';
    for (const error of [
      new ApiError('Not found', 404),
      new ApiError('Server error', 500),
      new TypeError('Failed to fetch'),
      new TypeError('NetworkError when attempting to fetch resource.'),
      new TypeError('Load failed'),
      aborted,
    ]) {
      expect(shouldReport(error)).toBe(false);
      reportError(error);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('sends one copy of the same error a minute, and at most ten a page', () => {
    vi.useFakeTimers();
    try {
      const same = new Error('same');
      reportError(same);
      reportError(same);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      vi.advanceTimersByTime(61_000);
      reportError(same);
      expect(fetchMock).toHaveBeenCalledTimes(2);

      for (let i = 0; i < 20; i += 1) reportError(new Error(`different ${i}`));
      expect(fetchMock).toHaveBeenCalledTimes(10);
    } finally {
      vi.useRealTimers();
    }
  });

  it('never throws, and never reports its own failure', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
    expect(() => reportError(new Error('first'))).not.toThrow();
    await Promise.resolve();
    fetchMock.mockImplementation(() => {
      throw new Error('fetch itself broke');
    });
    expect(() => reportError(new Error('second'))).not.toThrow();
    expect(() => reportError('not an error')).not.toThrow();
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('cuts what it sends to what the server takes', () => {
    const error = new Error('x'.repeat(10_000));
    error.name = 'N'.repeat(500);
    reportError(error);
    const [{ body }] = sent();
    expect(body.kind).toHaveLength(200);
    expect(body.message).toHaveLength(4000);
  });

  it('is off unless turned on', () => {
    errorReporting.enabled = false;
    reportError(new Error('quiet'));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('receives what is logged as an error, not its values', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const patron = { name: 'Agatha Plant', email: 'agatha@example.org' };

    logger.error('Renewal failed', new RangeError('Invalid time value'), patron);
    logger.error('Checkout failed', { error: new SyntaxError('Unexpected token') });
    logger.error('Hold failed', patron);
    logger.error('Load failed', new ApiError('Server error', 500));

    const bodies = sent().map((s) => s.body);
    expect(bodies.map((b) => [b.kind, b.message])).toEqual([
      ['RangeError', 'Invalid time value'],
      ['SyntaxError', 'Unexpected token'],
      ['Error', 'Hold failed'],
    ]);
    expect(JSON.stringify(bodies)).not.toContain('Agatha');
    expect(JSON.stringify(bodies)).not.toContain('agatha@');
  });
});
