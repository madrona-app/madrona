import { describe, it, expect, vi } from 'vitest';
import { uploadStore } from '../../contexts/uploadStore';

// Its own file: the store is a module singleton, and other tests leave uploads
// that never finish holding its concurrency slots.
vi.mock('../../lib/api/media', () => ({ uploadMedia: vi.fn() }));
// Keep the real threshold; replace only the upload itself.
vi.mock('../../lib/api/mediaMultipart', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/mediaMultipart')>()),
  uploadMediaInParts: vi.fn(),
}));

import { uploadMedia } from '../../lib/api/media';
import { MULTIPART_THRESHOLD, uploadMediaInParts } from '../../lib/api/mediaMultipart';

/** A File that reports a large size without allocating it. */
function sized(name: string, size: number): File {
  const f = new File([new Uint8Array(1)], name, { type: 'image/tiff' });
  Object.defineProperty(f, 'size', { value: size });
  return f;
}

describe('uploadStore: which upload a file takes', () => {
  it('sends a file over the threshold in parts, and one at the threshold whole', async () => {
    vi.mocked(uploadMediaInParts).mockResolvedValue({ media_id: 'm-big' });
    vi.mocked(uploadMedia).mockResolvedValue({ media_id: 'm-small' } as never);
    uploadStore.addFiles([sized('big.tif', MULTIPART_THRESHOLD + 1)], 'org-1', 'folder-1');
    uploadStore.addFiles([sized('small.tif', MULTIPART_THRESHOLD)], 'org-1');
    await vi.waitFor(() => {
      const byName = Object.fromEntries(uploadStore.getState().uploads.map((u) => [u.file.name, u.mediaId]));
      expect(byName).toEqual({ 'big.tif': 'm-big', 'small.tif': 'm-small' });
    });
    expect(vi.mocked(uploadMediaInParts).mock.calls[0].slice(0, 3)).toEqual([
      'org-1', expect.any(File), { folder_id: 'folder-1' },
    ]);
    expect(vi.mocked(uploadMedia)).toHaveBeenCalledTimes(1);
  });
});
