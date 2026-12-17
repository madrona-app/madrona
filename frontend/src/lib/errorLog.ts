/**
 * Crashes in the browser, sent to Madrona's own error log on the server
 * (backend/app/services/error_log.py), where platform admins read them on
 * the Errors page. They go nowhere else: this is the library's own server.
 *
 * Sent: the error's name, message and stack, and the page's path without
 * its query string (the server reduces the path further). Not sent: errors
 * the server already keeps (an ApiError is the server's answer to a
 * request), and a lost connection, which is not a bug.
 *
 * Reporting must never make things worse: it never throws, never reports
 * its own failures, sends one copy of the same error a minute, and at most
 * ten a page.
 */

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api';
const MAX_PER_PAGE = 10;
const SAME_ERROR_MS = 60_000;

/** Off in unit tests, where nothing is listening; tests turn it on. */
export const errorReporting = { enabled: import.meta.env.MODE !== 'test' };

const lastSent = new Map<string, number>();
let sentThisPage = 0;

/** For tests. */
export function resetErrorReporting(): void {
  lastSent.clear();
  sentThisPage = 0;
}

const CONNECTION_LOST = /^(Failed to fetch|NetworkError when attempting to fetch resource\.|Load failed)/;

/** Whether an error is one for the log, not one the server keeps already. */
export function shouldReport(error: Error): boolean {
  if (error.name === 'ApiError' || error.name === 'AbortError') return false;
  if (error.name === 'TypeError' && CONNECTION_LOST.test(error.message)) return false;
  return true;
}

export function reportError(error: unknown): void {
  try {
    if (!errorReporting.enabled) return;
    const err = error instanceof Error ? error : new Error(String(error));
    if (!shouldReport(err)) return;
    const stack = err.stack ?? '';
    const key = `${err.name}|${err.message}|${stack.split('\n').slice(0, 3).join('|')}`;
    const now = Date.now();
    if (sentThisPage >= MAX_PER_PAGE || (lastSent.get(key) ?? -Infinity) > now - SAME_ERROR_MS) return;
    lastSent.set(key, now);
    sentThisPage += 1;
    void fetch(`${API_BASE}/errors/report`, {
      method: 'POST',
      credentials: 'include',
      keepalive: true,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        kind: (err.name || 'Error').slice(0, 200),
        message: err.message.slice(0, 4000),
        stack: stack.slice(0, 20000),
        path: window.location.pathname.slice(0, 2000),
      }),
    }).catch(() => {
      // A report that can't be sent is dropped, never reported.
    });
  } catch {
    // Never let reporting an error become one.
  }
}

let installed = false;

/**
 * Report errors that escape React and every other handler. Sentry, when it
 * is set up, has handlers of its own for the same errors.
 */
export function installErrorReporting(): void {
  if (installed) return;
  installed = true;
  window.addEventListener('error', (event) => {
    // A cross-origin script's error has no error object and says nothing.
    if (event.error) reportError(event.error);
  });
  window.addEventListener('unhandledrejection', (event) => {
    const error = event.reason instanceof Error ? event.reason : new Error(String(event.reason));
    // eslint-disable-next-line no-console -- the one record in the console
    console.error('[Madrona] Unhandled promise rejection:', error);
    reportError(error);
  });
}
