import { afterEach, describe, it, expect, vi } from 'vitest';
import { exportIllDirectory, illSearchAt, loadIllDirectory, searchIll, type IllResults } from '../../lib/api/ill';

const answer = (found: number, done: boolean, titles: { key: string; title: string }[] = [], order: string[] = []) =>
  ({ titles, order, total: found, catalogs: [], searching: done ? 0 : 1, more: false, done });
const QUERY = { q: ' emma ', title: '', author: 'austen', subject: '', isbn: '' };

function streaming(...chunks: string[]) {
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      for (const chunk of chunks) c.enqueue(new TextEncoder().encode(chunk));
      c.close();
    },
  });
  const fetch = vi.fn().mockResolvedValue(new Response(body, { status: 200 }));
  vi.stubGlobal('fetch', fetch);
  return fetch;
}
afterEach(() => vi.unstubAllGlobals());

async function heard() {
  const all: number[] = [];
  await searchIll(illSearchAt('org'), QUERY, (r) => all.push(r.total));
  return all;
}

describe('searchIll', () => {
  it('hears what has been found as it comes, however it is cut up', async () => {
    const [a, b, c] = [answer(0, false), answer(3, false), answer(5, true)].map((x) => `${JSON.stringify(x)}\n`);
    const fetch = streaming(a, b.slice(0, 10), b.slice(10) + c.slice(0, 5), c.slice(5));
    expect(await heard()).toEqual([0, 3, 5]);
    expect(fetch.mock.calls[0][0]).toMatch(/\/organizations\/org\/ill\/search\/stream\?q=emma&author=austen$/);
  });

  it('is told of a title once, and again only if it changes', async () => {
    const emma = { key: 'e', title: 'Emma' };
    streaming(...[
      answer(1, false, [emma, { key: 'p', title: 'Persuasion' }], ['e', 'p']),
      answer(2, false, [{ key: 'n', title: 'Northanger Abbey' }], ['n', 'e', 'p']),
      // Pushed out by others, and changed.
      answer(3, true, [{ key: 'e', title: 'Emma!' }], ['n', 'e']),
    ].map((x) => `${JSON.stringify(x)}\n`));
    const all: IllResults[] = [];
    await searchIll(illSearchAt('org'), QUERY, (r) => all.push(r));
    expect(all.map((r) => r.titles.map((t) => t.title))).toEqual([
      ['Emma', 'Persuasion'], ['Northanger Abbey', 'Emma', 'Persuasion'], ['Northanger Abbey', 'Emma!'],
    ]);
    // What didn’t change is the same thing, so that it isn’t drawn again.
    expect(all[1].titles[2]).toBe(all[0].titles[1]);
    expect(all[0]).not.toHaveProperty('order');
  });

  it('takes the last when several come together, and one with no line end', async () => {
    streaming(`${JSON.stringify(answer(1, false))}\n${JSON.stringify(answer(2, false))}\n`, JSON.stringify(answer(4, true)));
    expect(await heard()).toEqual([2, 4]);
  });

  it('says when it stopped short', async () => {
    streaming(`${JSON.stringify(answer(1, false))}\n`);
    await expect(heard()).rejects.toThrow(/stopped before every library/);
  });

  it('says why it was refused', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ error: { message: 'Give something to look for' } }), { status: 422 })));
    await expect(heard()).rejects.toThrow('Give something to look for');
  });
});

describe('a spreadsheet of libraries', () => {
  it('is given as one a spreadsheet reads as it is', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('﻿Code,Name\r\nOAK,Öak\r\n', { status: 200, headers: { 'Content-Type': 'text/csv; charset=utf-8' } })));
    const { blob, filename } = await exportIllDirectory('org');
    const bytes = await new Promise<Uint8Array>((done) => {
      const reader = new FileReader();
      reader.onload = () => done(new Uint8Array(reader.result as ArrayBuffer));
      reader.readAsArrayBuffer(blob);
    });
    expect([...bytes.slice(0, 7)]).toEqual([0xef, 0xbb, 0xbf, ...new TextEncoder().encode('Code')]);
    expect(filename).toBe('libraries.csv');
  });

  it('is sent to be checked, or loaded', async () => {
    const fetch = vi.fn().mockImplementation(() => Promise.resolve(new Response('{"add":0}', { status: 200, headers: { 'Content-Type': 'application/json' } })));
    vi.stubGlobal('fetch', fetch);
    const file = new File(['Code'], 'libraries.csv');
    for (const check of [true, false]) {
      expect(await loadIllDirectory('org', file, check)).toEqual({ add: 0 });
      const [url, { method, body }] = fetch.mock.lastCall as [string, { method: string; body: FormData }];
      expect([url, method, body.get('dry_run')]).toEqual([expect.stringMatching(/\/organizations\/org\/ill\/directory\/load$/), 'POST', String(check)]);
    }
  });
});
