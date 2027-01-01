/**
 * The app and the server agree.
 *
 * Every other test checks one side alone, so a button could call an address the
 * server doesn't have, or read a field it never sends, and pass them all. Here
 * the calls are read from the app's source (serverCalls.ts) and compared with
 * what the server says it answers (api-routes.txt) and sends (api-replies.txt),
 * which the server's own tests keep current.
 */
import fs from 'node:fs';
import path from 'node:path';
import ts from 'typescript';
import { beforeAll, describe, expect, it } from 'vitest';
import { matchRoutes, parseRoutes } from './matchRoutes';
import { parseReplies, ReplyChecker, type Mismatch } from './replies';
import { CallReader, loadProgram, type ServerCall } from './serverCalls';

const read = (file: string) => fs.readFileSync(path.join(import.meta.dirname, file), 'utf8');

/** Calls whose address can't be read from the source, and why each is fine. */
const ADDRESS_NOT_READ: Record<string, string> = {
  'src/lib/api/admin.ts *': 'the address is the one argument of a download helper; its callers are read',
  'src/lib/api/discover.ts /api': 'the custom-domain form of an address listed in full beside it',
  'src/lib/api/ill.ts /api*/title': 'one of two kinds of request, each with its own list',
  'src/lib/api/ill.ts /api*/stream': 'one of two kinds of request, each with its own list',
  'src/lib/download.ts *': 'downloads whatever address it is given',
  'src/lib/api/mediaMultipart.ts *': 'an upload address the server signed and sent',
  'src/pages/media/MediaDetailPage/index.tsx *': 'an image description the server sent the address of',
  'src/pages/content/components/blocks/NewsletterSignupBlock.tsx *': 'an address staff type into the block',
  'src/pages/content/components/blocks/NewsletterSignupBlock.tsx ': 'an address staff type into the block',
  'src/pages/content/components/blocks/FormBlock.tsx *': 'an address staff type into the block',
  'src/pages/content/components/blocks/FormBlock.tsx ': 'an address staff type into the block',
  'src/lib/api/library.ts /api/organizations/*/library/reports/*': 'the report is the one on the page; each has an address of its own',
};

describe('the app and the server', () => {
  const routes = parseRoutes(read('api-routes.txt'));
  const verdict = matchRoutes(routes);
  let calls: ServerCall[];
  let mismatches: Mismatch[];
  let compared: number;

  beforeAll(() => {
    const program = loadProgram();
    const reader = new CallReader(program);
    calls = reader.serverCalls((c) => verdict(c) === 'ok');
    const replies = new ReplyChecker(program, routes, parseReplies(read('api-replies.txt')));
    mismatches = replies.check(reader, calls);
    compared = replies.compared;
  }, 180_000);

  const key = (c: ServerCall) => `${c.at.replace(/:\d+( .*)?$/, '')} ${c.address}`;

  it('reads the calls', () => {
    // Far fewer would mean the reader stopped understanding the source.
    expect(calls.length).toBeGreaterThan(1700);
    expect(compared).toBeGreaterThan(700);
  });

  it('calls only addresses the server answers, the way it answers them', () => {
    const wrong = calls
      .filter((c) => verdict(c) !== 'ok' && !(key(c) in ADDRESS_NOT_READ))
      .map((c) => `${c.at}: ${c.method} ${c.address} (${verdict(c)})`);
    expect(wrong).toEqual([]);
  });

  it('expects in a reply only what the server sends', () => {
    const wrong = mismatches.map((m) => `${m.at}: ${m.route} ${m.field}: ${m.problem}`);
    expect(wrong).toEqual([]);
  });

  it('lists no exception that is no longer needed', () => {
    const unread = new Set(calls.filter((c) => verdict(c) !== 'ok').map(key));
    expect(Object.keys(ADDRESS_NOT_READ).filter((k) => !unread.has(k))).toEqual([]);
  });
});

describe('the check itself', () => {
  const ROUTES = `GET /api/things
GET /api/things/{thing_id}
GET /api/things/recent
GET /api/things/{thing_id}.pdf
POST /api/things token
GET /api/files/{path:path}`;
  const REPLIES = `Thing: id string, name string?, size number, tags Tag[], extra object
Tag: label string
GET /api/things = Thing[]
GET /api/things/{thing_id} = Thing`;

  /** The calls and mismatches of a small app. */
  function inspect(source: string) {
    const file = path.resolve(import.meta.dirname, '../../sample.ts');
    const options: ts.CompilerOptions = { strict: true, target: ts.ScriptTarget.ES2022, noLib: false, types: [] };
    const host = ts.createCompilerHost(options);
    const { getSourceFile, fileExists, readFile } = host;
    const text = `declare function apiFetch<T>(address: string, options?: { method?: string }): Promise<T>;
declare function validate<T>(schema: { _output: T }, data: unknown): T;
export {};
${source}`;
    host.fileExists = (f) => f === file || fileExists(f);
    host.readFile = (f) => (f === file ? text : readFile(f));
    host.getSourceFile = (f, v) => (f === file ? ts.createSourceFile(f, text, v, true) : getSourceFile(f, v));
    const program = ts.createProgram([file], options, host);
    const verdict = matchRoutes(parseRoutes(ROUTES));
    const reader = new CallReader(program);
    const calls = reader.serverCalls((c) => verdict(c) === 'ok');
    return {
      calls: calls.map((c) => `${c.method} ${c.address}: ${verdict(c)}`),
      replies: new ReplyChecker(program, parseRoutes(ROUTES), parseReplies(REPLIES)).check(reader, calls).map((m) => `${m.field}: ${m.problem}`),
    };
  }

  it('follows an address to where it is written', () => {
    const { calls } = inspect(`
      const BASE = '/things';
      const load = (address: string) => apiFetch<unknown>(address);
      export const one = (id: string) => apiFetch<unknown>(\`\${BASE}/\${id}\`);
      export const recent = () => load('/things/recent');`);
    expect(calls.sort()).toEqual(['GET /api/things/*: ok', 'GET /api/things/recent: ok']);
  });

  it('notices an address, a method and a missing token', () => {
    const { calls } = inspect(`
      export const gone = () => apiFetch<unknown>('/thing');
      export const wrong = (id: string) => apiFetch<unknown>(\`/things/\${id}\`, { method: 'DELETE' });
      export const bare = () => fetch('/api/things', { method: 'POST' });`);
    expect(calls.sort()).toEqual([
      'DELETE /api/things/*: wrong method', 'GET /api/thing: no such address', 'POST /api/things: no token',
    ]);
  });

  it('notices a field the server never sends, or sends as something else', () => {
    const { replies } = inspect(`
      interface Thing { id: string; title: string; size: string; tags: { label: string; color: string }[]; note?: string }
      export const one = (id: string) => apiFetch<Thing>(\`/things/\${id}\`);`);
    expect(replies).toEqual([
      '.title: the server never sends it',
      '.size: the app expects string, the server sends number',
      '.tags[].color: the server never sends it',
    ]);
  });

  it('checks the schema a reply is put through', () => {
    const { replies } = inspect(`
      declare const Schema: { _output: { items: string[] } };
      export async function list() { const data = await apiFetch('/things'); return validate(Schema, data); }`);
    expect(replies).toEqual(['(the whole reply): the app expects object, the server sends list']);
  });

  it('accepts what matches', () => {
    const { calls, replies } = inspect(`
      interface Thing { id: string; name: string | null; size: number; tags: { label: string }[]; note?: string; extra: Record<string, unknown> }
      export const all = () => apiFetch<Thing[]>('/things');
      export const file = (name: string) => fetch(\`/api/files/a/b/\${name}\`);`);
    expect(replies).toEqual([]);
    expect(calls.every((c) => c.endsWith(': ok'))).toBe(true);
  });
});
