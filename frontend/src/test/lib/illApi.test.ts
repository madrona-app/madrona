import { afterEach, describe, it, expect, vi } from 'vitest';
import { illSearchAt, searchIll, type IllResults } from '../../lib/api/ill';

const answer = (found: number, done: boolean): IllResults => ({ titles: [], total: found, catalogs: [], searching: done ? 0 : 1, done });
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
