import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { downloadFromApi, filenameFromHeader } from '../../lib/download';

describe('filenameFromHeader', () => {
  it.each([
    [`attachment; filename="Budget - .csv"; filename*=UTF-8''Budget%20-%20%E6%B5%B7.csv`, 'Budget - 海.csv'],
    ['attachment; filename="Budget - Boats.csv"', 'Budget - Boats.csv'],
    ['attachment; filename=budget.csv', 'budget.csv'],
    [`attachment; filename="plain.csv"; filename*=UTF-8''%E6%B5`, 'plain.csv'],
    ['attachment', null],
    [null, null],
  ])('reads %s', (header, name) => {
    expect(filenameFromHeader(header)).toBe(name);
  });
});

describe('downloadFromApi', () => {
  const saved: string[] = [];
  const fetchMock = vi.fn();

  beforeEach(() => {
    saved.length = 0;
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
    URL.createObjectURL = vi.fn(() => 'blob:file');
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      saved.push(this.download);
    });
    document.cookie = 'csrf_token=the-token';
  });

  afterEach(() => {
    document.cookie = 'csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT';
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('sends the token the API refuses a POST without, and keeps the name it gives', async () => {
    fetchMock.mockResolvedValue(
      new Response('%PDF', {
        headers: {
          'Content-Type': 'application/pdf',
          'Content-Disposition': `attachment; filename="Shipments.pdf"; filename*=UTF-8''Shipments%20-%20%E6%B5%B7.pdf`,
        },
      })
    );
    await downloadFromApi('/organizations/o/x', { phase: 'install' }, 'fallback.pdf');

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toMatch(/\/api\/organizations\/o\/x$/);
    expect(init.method).toBe('POST');
    expect(new Headers(init.headers).get('X-CSRF-Token')).toBe('the-token');
    expect(JSON.parse(init.body)).toEqual({ phase: 'install' });
    expect(saved).toEqual(['Shipments - 海.pdf']);
  });

  it('falls back to the name it was given', async () => {
    fetchMock.mockResolvedValue(new Response('a,b', { headers: { 'Content-Type': 'text/csv' } }));
    await downloadFromApi('/x', {}, 'budget.csv');
    expect(saved).toEqual(['budget.csv']);
  });

  it("saves nothing when refused, and says the API's reason", async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ error: { code: 'not_found', message: 'Exhibition not found' } }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      })
    );
    await expect(downloadFromApi('/x', {}, 'x.pdf')).rejects.toThrow('Exhibition not found');
    expect(saved).toEqual([]);
  });
});
