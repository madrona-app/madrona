import { readFileSync, readdirSync, statSync } from 'fs';
import { join } from 'path';

import { describe, it, expect } from 'vitest';

/**
 * No timer whose callback reads a browser global may be left uncancellable.
 *
 * A bare setTimeout outlives the component that set it. When its callback
 * reads `document` or `window`, it can fire after a test has torn the DOM
 * down, and Vitest fails the whole run on the resulting
 * "ReferenceError: document is not defined", with every test passing. In
 * the app it does work against a page that is gone. Eight such timers were
 * found, five of them copies of one section-raise animation; one copy had a
 * `typeof document` guard added after the flake had already been seen once.
 *
 * Schedule these through useTimeouts (src/hooks/useTimeouts.ts), which
 * cancels a component's timers on unmount, or keep the ID and return a way
 * to cancel it, as navigateToSection does.
 *
 * This guards the shape, not the instances: a setTimeout call whose
 * callback reads a browser global must have its result kept (assigned,
 * returned, or stored in a collection).
 */

const SRC = join(__dirname, '..');
const GLOBALS = /(?<![\w.])(document|window|localStorage|sessionStorage|navigator)\./;

function sourceFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === 'test' || entry === 'node_modules') continue;
      out.push(...sourceFiles(full));
    } else if (/\.tsx?$/.test(entry) && !/\.d\.ts$/.test(entry)) {
      out.push(full);
    }
  }
  return out;
}

/** The text of a call's argument list, from its opening paren. */
function callArgs(source: string, openParen: number): string {
  let depth = 0;
  for (let i = openParen; i < source.length; i += 1) {
    const c = source[i];
    if (c === '(' || c === '[' || c === '{') depth += 1;
    else if (c === ')' || c === ']' || c === '}') {
      depth -= 1;
      if (depth === 0) return source.slice(openParen, i + 1);
    }
  }
  return source.slice(openParen);
}

function uncancellableTimers(source: string): number[] {
  const lines: number[] = [];
  for (const match of source.matchAll(/(?:window\.)?setTimeout\s*\(/g)) {
    const start = match.index!;
    const args = callArgs(source, start + match[0].length - 1);
    if (!GLOBALS.test(args)) continue;
    const lineStart = source.lastIndexOf('\n', start) + 1;
    const before = source.slice(lineStart, start);
    const kept = /(=|return|\.add\(|\.push\()\s*$/.test(before);
    if (!kept) lines.push(source.slice(0, start).split('\n').length);
  }
  return lines;
}

/**
 * Mocks that resolve on a real-time timer, in test files.
 *
 * `mockImplementation(() => new Promise(r => setTimeout(r, 100)))` holds a
 * request open so a test can see the loading state, but the test then ends
 * with the request still pending. It resolves 100 ms later, during the next
 * test (whose mocks the component's handler then calls) or after the file's
 * DOM is torn down, where React's `window` read failed main's CI with
 * "ReferenceError: window is not defined". Nine tests did this.
 *
 * Hold the request with deferred() from test/utils/deferred instead, and
 * settle it before the test ends.
 */
function delayedMockResolutions(source: string): number[] {
  const pattern =
    /(?:\.mock(?:Implementation|ImplementationOnce|ReturnValue|ReturnValueOnce|ResolvedValue)\s*\(|vi\.fn\s*\()\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>\s*(?:\{\s*return\s+)?new Promise[^;]{0,120}?setTimeout\(/g;
  return [...source.matchAll(pattern)].map((m) => source.slice(0, m.index).split('\n').length);
}

function testFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) out.push(...testFiles(full));
    else if (/\.test\.tsx?$/.test(entry)) out.push(full);
  }
  return out;
}

describe('timer cleanup', () => {
  it('never leaves a timer that reads a browser global uncancellable', () => {
    const offenders: string[] = [];
    for (const file of sourceFiles(SRC)) {
      const source = readFileSync(file, 'utf8');
      if (!source.includes('setTimeout')) continue;
      for (const line of uncancellableTimers(source)) {
        offenders.push(`${file.slice(SRC.length + 1)}:${line}`);
      }
    }

    expect(
      offenders,
      'These setTimeout callbacks read document/window but their timers cannot be ' +
        'cancelled, so they can fire after unmount (or after a test tears the DOM ' +
        'down). Use useTimeouts from src/hooks/useTimeouts.ts:\n  ' +
        offenders.join('\n  '),
    ).toEqual([]);
  });

  it('never resolves a mocked request on a real-time timer in a test', () => {
    const offenders: string[] = [];
    for (const file of testFiles(join(SRC, 'test'))) {
      if (file === __filename) continue;
      const source = readFileSync(file, 'utf8');
      for (const line of delayedMockResolutions(source)) {
        offenders.push(`${file.slice(SRC.length + 1)}:${line}`);
      }
    }

    expect(
      offenders,
      'These mocks resolve on a real-time setTimeout, so the request is still pending ' +
        'when the test ends and the component finishes afterwards. Hold it with ' +
        'deferred() from test/utils/deferred and settle it before the test ends:\n  ' +
        offenders.join('\n  '),
    ).toEqual([]);
  });
});
