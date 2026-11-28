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
});
