import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { uploadMediaInParts } from '../../lib/api/mediaMultipart';
import * as apiClient from '../../lib/apiClient';

vi.mock('../../lib/apiClient', () => ({ apiFetch: vi.fn() }));
const apiFetch = vi.mocked(apiClient.apiFetch);

type Answer = { status: number; etag?: string | null };
let answer: (url: string, body: Blob) => Answer;
const puts: { url: string; size: number }[] = [];

class FakeXHR {
  upload: { onprogress: ((e: { loaded: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  status = 0;
  private url = '';
  private etag: string | null = null;
  open(_method: string, url: string) { this.url = url; }
  getResponseHeader(name: string) { return name === 'ETag' ? this.etag : null; }
  send(body: Blob) {
    queueMicrotask(() => {
      puts.push({ url: this.url, size: body.size });
      const r = answer(this.url, body);
      if (r.status === 0) { this.onerror?.(); return; }
      this.status = r.status;
      this.etag = r.etag === undefined ? `"etag-${this.url.split('part=')[1]}"` : r.etag;
      this.upload.onprogress?.({ loaded: body.size });
      this.onload?.();
    });
  }
}

const PART = 4; // bytes, to keep the test file small
function routes(partCount: number) {
  apiFetch.mockImplementation(async (path: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(init.body as string) : {};
    if (path.endsWith('/media/uploads')) return { upload: 'ticket-1', part_size: PART, part_count: partCount };
    if (path.endsWith('/parts')) {
      return { urls: Object.fromEntries(body.part_numbers.map((n: number) => [String(n), `https://store/obj?part=${n}`])) };
    }
    if (path.endsWith('/complete')) return { media_id: 'm-1', parts: body.parts, fields: body };
    if (path.endsWith('/abort')) return undefined;
    throw new Error(`unexpected ${path}`);
  });
}

function file(size: number) {
  return new File([new Uint8Array(size)], 'scan.tif', { type: 'image/tiff' });
}

const calls = (suffix: string) => apiFetch.mock.calls.filter(([p]) => (p as string).endsWith(suffix));

beforeEach(() => {
  vi.clearAllMocks();
  puts.length = 0;
  answer = () => ({ status: 200 });
  vi.stubGlobal('XMLHttpRequest', FakeXHR);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('uploadMediaInParts', () => {
  it('starts, sends every part to its signed URL, and completes with the parts in order', async () => {
    routes(3);
    const progress: number[] = [];
    const result = await uploadMediaInParts('org-1', file(10), { folder_id: 'f-1' }, (p) => progress.push(p));

    const [startPath, startInit] = calls('/media/uploads')[0];
    expect(startPath).toBe('/organizations/org-1/media/uploads');
    expect(JSON.parse(startInit!.body as string)).toEqual({ filename: 'scan.tif', content_type: 'image/tiff', size: 10 });
    expect(puts.map((p) => p.size).sort()).toEqual([2, 4, 4]); // the last part is the remainder
    const done = result as unknown as { parts: { part_number: number; etag: string }[]; fields: Record<string, string> };
    expect(done.parts).toEqual([
      { part_number: 1, etag: '"etag-1"' }, { part_number: 2, etag: '"etag-2"' }, { part_number: 3, etag: '"etag-3"' },
    ]);
    expect(done.fields).toMatchObject({ upload: 'ticket-1', folder_id: 'f-1' });
    expect(progress.at(-1)).toBe(1);
    expect(calls('/abort')).toHaveLength(0);
  });

  it('asks for signed URLs a batch at a time', async () => {
    routes(45);
    await uploadMediaInParts('org-1', file(45 * PART), {}, () => {});
    const batches = calls('/parts').map(([, init]) => JSON.parse(init!.body as string).part_numbers.length);
    expect(batches.sort((a, b) => a - b)).toEqual([5, 20, 20]);
  });

  it('sends a failed part again on its own', async () => {
    vi.useFakeTimers();
    routes(2);
    let failures = 0;
    answer = (url) => (url.endsWith('part=2') && failures++ < 2 ? { status: 0 } : { status: 200 });
    const pending = uploadMediaInParts('org-1', file(8), {}, () => {});
    await vi.runAllTimersAsync();
    await expect(pending).resolves.toMatchObject({ media_id: 'm-1' });
    expect(puts.filter((p) => p.url.endsWith('part=2'))).toHaveLength(3);
    expect(puts.filter((p) => p.url.endsWith('part=1'))).toHaveLength(1);
  });

  it('signs a part again when its URL has expired', async () => {
    vi.useFakeTimers();
    routes(1);
    let first = true;
    answer = () => (first ? ((first = false), { status: 403 }) : { status: 200 });
    const pending = uploadMediaInParts('org-1', file(4), {}, () => {});
    await vi.runAllTimersAsync();
    await expect(pending).resolves.toMatchObject({ media_id: 'm-1' });
    const asked = calls('/parts').map(([, init]) => JSON.parse(init!.body as string).part_numbers);
    expect(asked).toEqual([[1], [1]]);
  });

  it('gives up after the retries, cancels the upload and says why', async () => {
    vi.useFakeTimers();
    routes(2);
    answer = (url) => (url.endsWith('part=2') ? { status: 500 } : { status: 200 });
    const pending = uploadMediaInParts('org-1', file(8), {}, () => {});
    const outcome = expect(pending).rejects.toThrow('Storage refused a part of the file (HTTP 500).');
    await vi.runAllTimersAsync();
    await outcome;
    expect(calls('/abort')).toHaveLength(1);
    expect(calls('/complete')).toHaveLength(0);
  });

  it('a part with no ETag is a failure, not a silent success', async () => {
    vi.useFakeTimers();
    routes(1);
    answer = () => ({ status: 200, etag: null });
    const pending = uploadMediaInParts('org-1', file(4), {}, () => {});
    const outcome = expect(pending).rejects.toThrow('no ETag');
    await vi.runAllTimersAsync();
    await outcome;
  });
});
