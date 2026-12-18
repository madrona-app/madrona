/**
 * Error reports from the browser, to Sentry or to any service that takes
 * Sentry's reports (GlitchTip, for one).
 *
 * Only active when VITE_SENTRY_DSN is configured AND the build is not a
 * development one.
 *
 * "Safe to leave empty in development" was the intent, but frontend/.env
 * carries a real DSN, so local runs reported into the same project as the
 * deployed app — tagged environment=development, with localhost URLs — and
 * became the majority of its unresolved issues, burying real ones. Set
 * VITE_SENTRY_ALLOW_DEV=true to opt a local build back in.
 *
 * What a report carries
 * ---------------------
 * No patron data goes to an error-reporting service, whoever runs it. A report
 * says what went wrong and where: the kind of error, the stack trace, the
 * page's path with every id, number and token replaced by ":id", the browser
 * and system, and breadcrumbs reduced to what kind of step each was (for a
 * request: its method, path and status). It carries no values: not query
 * strings, not what was typed or clicked, not console output, not the error's
 * message unless it is one of the browser's own messages about code (an error
 * message can quote what someone typed). The same rule as the server's
 * (backend/app/sentry.py).
 *
 * `scrubEvent` and `scrubBreadcrumb` rebuild each report from lists of what
 * may go, so anything a later SDK version adds is left out, not sent.
 */
import * as Sentry from '@sentry/react';
import type { Breadcrumb, ErrorEvent, Event, Exception, StackFrame } from '@sentry/react';

const DSN = import.meta.env.VITE_SENTRY_DSN || '';
const ENVIRONMENT =
  import.meta.env.VITE_SENTRY_ENVIRONMENT || import.meta.env.MODE;
const ALLOW_DEV = import.meta.env.VITE_SENTRY_ALLOW_DEV === 'true';

export const FILTERED = '[Filtered]';

/** Whether this build should report to Sentry at all. */
export const sentryEnabled = Boolean(DSN) && (ENVIRONMENT !== 'development' || ALLOW_DEV);

/**
 * The browser's own messages about code, which never hold data: the names in
 * them are names in the program. Any other message is replaced.
 */
const CODE_MESSAGES: RegExp[] = [
  /^Cannot (read|set) properties of (undefined|null) \((reading|setting) '[\w$]+'\)$/,
  /^Cannot read property '[\w$]+' of (undefined|null)$/,
  /^[\w$.]+(\(\.\.\.\))? is not (a function|iterable|a constructor|defined|an object)$/,
  /^[\w$.]+ is (null|undefined)$/,
  /^can't access property "[\w$]+", [\w$.]+ is (null|undefined)$/,
  /^(undefined|null) is not an object \(evaluating '[\w$.]+'\)$/,
  /^Can't find variable: [\w$]+$/,
  /^Cannot access '[\w$]+' before initialization$/,
  /^Assignment to constant variable\.$/,
  /^Cannot convert undefined or null to object$/,
  /^Maximum call stack size exceeded$/,
  /^Failed to fetch( \([\w.-]+(:\d+)?\))?$/,
  /^NetworkError when attempting to fetch resource\.( \([\w.-]+(:\d+)?\))?$/,
  /^Load failed( \([\w.-]+(:\d+)?\))?$/,
  /^Failed to fetch dynamically imported module: [^?#\s]+$/,
  /^Loading chunk [\w-]+ failed\.$/,
];

const EVENT_KEYS = [
  'event_id', 'timestamp', 'start_timestamp', 'level', 'platform', 'logger',
  'release', 'dist', 'environment', 'sdk', 'transaction', 'fingerprint', 'type',
] as const;
const CONTEXTS = new Set(['browser', 'os', 'device', 'culture', 'runtime', 'app', 'react']);
const TRACE_CONTEXT = ['trace_id', 'span_id', 'parent_span_id', 'op', 'origin', 'status'] as const;
const TAGS = new Set(['organization_id']);
const FRAME_KEYS = [
  'function', 'module', 'lineno', 'colno', 'in_app', 'platform',
  'context_line', 'pre_context', 'post_context',
] as const;
const MECHANISM_KEYS = ['type', 'handled', 'synthetic', 'exception_id', 'parent_id', 'is_exception_group', 'source'] as const;
const CRUMB_KEYS = ['timestamp', 'type', 'category', 'level'] as const;
const ROUTE_WORD = /^[a-z]+(?:[-_][a-z]+)*$/;

function pick<T extends object>(source: T, keys: readonly string[]): Partial<T> {
  const out: Record<string, unknown> = {};
  for (const key of keys) {
    if (key in source) out[key] = (source as Record<string, unknown>)[key];
  }
  return out as Partial<T>;
}

/**
 * A URL's path with every segment that is not a plain word replaced by ":id":
 * `/library/patrons/3f2a…/loans?q=smith` becomes `/library/patrons/:id/loans`.
 * No scheme, host, query or fragment.
 */
export function pathOf(url: unknown): string | undefined {
  if (typeof url !== 'string' || !url) return undefined;
  try {
    const { pathname } = new URL(url, 'http://relative.invalid');
    return pathname
      .split('/')
      .map((segment) => (segment === '' || (segment.length <= 32 && ROUTE_WORD.test(segment)) ? segment : ':id'))
      .join('/');
  } catch {
    return undefined;
  }
}

/** A script's address without its query or fragment (an inline script's is the page's). */
function scriptOf(url: unknown): string | undefined {
  if (typeof url !== 'string') return undefined;
  return url.split(/[?#]/)[0];
}

function scrubFrames(stacktrace: { frames?: StackFrame[] } | undefined) {
  if (!stacktrace || !Array.isArray(stacktrace.frames)) return undefined;
  return {
    frames: stacktrace.frames.map((frame) => {
      const out: StackFrame = pick(frame, FRAME_KEYS);
      const filename = scriptOf(frame.filename);
      const absPath = scriptOf(frame.abs_path);
      if (filename !== undefined) out.filename = filename;
      if (absPath !== undefined) out.abs_path = absPath;
      return out;
    }),
  };
}

function scrubException(value: Exception): Exception {
  const out: Exception = pick(value, ['type', 'module']);
  if (typeof value.value === 'string') {
    out.value = CODE_MESSAGES.some((pattern) => pattern.test(value.value as string)) ? value.value : FILTERED;
  }
  if (value.mechanism) {
    out.mechanism = pick(value.mechanism, MECHANISM_KEYS) as Exception['mechanism'];
  }
  const stacktrace = scrubFrames(value.stacktrace);
  if (stacktrace) out.stacktrace = stacktrace;
  return out;
}

/**
 * A breadcrumb says what kind of step it was; for a request, its method,
 * path (see pathOf) and status; for a page change, the paths. Never its
 * message, which for a click names the element and for the console is
 * what was logged.
 */
export function scrubBreadcrumb(crumb: Breadcrumb): Breadcrumb | null {
  try {
    const out: Breadcrumb = pick(crumb, CRUMB_KEYS);
    const data = (crumb.data ?? {}) as Record<string, unknown>;
    const kept: Record<string, unknown> = {};
    for (const key of ['method', 'status_code'] as const) {
      if (typeof data[key] === 'string' || typeof data[key] === 'number') kept[key] = data[key];
    }
    for (const key of ['url', 'from', 'to'] as const) {
      const path = pathOf(data[key]);
      if (path !== undefined) kept[key] = path;
    }
    if (Object.keys(kept).length) out.data = kept;
    return out;
  } catch {
    return null;
  }
}

/** The report rebuilt from what may go (see the top of this file). */
export function scrubEvent<T extends Event>(event: T): T | null {
  try {
    const out: Event = pick(event, EVENT_KEYS);

    const url = pathOf(event.request?.url);
    if (url !== undefined) out.request = { url };
    // Without a route, the SDK may name an error after the page's address.
    if (typeof event.transaction === 'string' && event.transaction.includes('/')) {
      out.transaction = pathOf(event.transaction);
    }

    if (Array.isArray(event.exception?.values)) {
      out.exception = { values: event.exception.values.map(scrubException) };
    }

    if (Array.isArray(event.breadcrumbs)) {
      out.breadcrumbs = event.breadcrumbs
        .map(scrubBreadcrumb)
        .filter((crumb): crumb is Breadcrumb => crumb !== null);
    }

    // A logged message may have been built from data. Its stack (the SDK
    // attaches one, see attachStacktrace) says where it came from.
    if ('message' in event) out.message = FILTERED;
    if (event.logentry) out.logentry = { message: FILTERED };
    if (Array.isArray(event.threads?.values)) {
      out.threads = {
        values: event.threads.values.map((thread) => ({
          ...pick(thread, ['id', 'name', 'crashed', 'current', 'main']),
          ...(thread.stacktrace ? { stacktrace: scrubFrames(thread.stacktrace) } : {}),
        })),
      };
    }

    const contexts: NonNullable<Event['contexts']> = {};
    for (const [key, value] of Object.entries(event.contexts ?? {})) {
      if (CONTEXTS.has(key)) contexts[key] = value;
    }
    if (event.contexts?.trace) {
      contexts.trace = pick(event.contexts.trace, TRACE_CONTEXT) as NonNullable<Event['contexts']>['trace'];
    }
    if (Object.keys(contexts).length) out.contexts = contexts;

    const tags: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(event.tags ?? {})) {
      if (TAGS.has(key)) tags[key] = value;
    }
    if (Object.keys(tags).length) out.tags = tags as Event['tags'];

    if (event.user?.id) out.user = { id: event.user.id };
    return out as T;
  } catch {
    return null;
  }
}

/** What the SDK starts with; the tests start it with the same. */
export function sentryOptions(): NonNullable<Parameters<typeof Sentry.init>[0]> {
  return {
    dsn: DSN,
    environment: ENVIRONMENT,
    tracesSampleRate: parseFloat(import.meta.env.VITE_SENTRY_TRACES_SAMPLE_RATE || '0.1'),
    replaysSessionSampleRate: 0,
    replaysOnErrorSampleRate: 0,
    dataCollection: {
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      urlQueryParams: false,
      databaseQueryData: false,
      stackFrameVariables: false,
      graphQL: { document: false, variables: false },
      genAI: { inputs: false, outputs: false },
    },
    // Messages are sent without their text, so each carries a stack to say
    // where in the code it was logged.
    attachStacktrace: true,
    // Browser sessions carry the browser's identity string; not sent.
    integrations: (defaults) => defaults.filter((integration) => integration.name !== 'BrowserSession'),

    beforeSend: (event) => scrubEvent(event as ErrorEvent),
    beforeBreadcrumb: (crumb) => scrubBreadcrumb(crumb),
    // Page loads and requests are not traced from the browser: their
    // addresses can hold search terms. The server's traces cover requests.
    beforeSendTransaction: () => null,

    ignoreErrors: [
      // Common browser noise
      'ResizeObserver loop',
      'Non-Error promise rejection',
    ],
  };
}

export function initSentry(): void {
  if (!sentryEnabled) return;
  Sentry.init(sentryOptions());
}

export function setSentryUser(userId: string, orgId?: string): void {
  if (!sentryEnabled) return;
  Sentry.setUser({ id: userId });
  if (orgId) {
    Sentry.setTag('organization_id', orgId);
  }
}

export function clearSentryUser(): void {
  if (!sentryEnabled) return;
  Sentry.setUser(null);
}
