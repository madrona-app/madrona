/**
 * Large media uploads, sent in parts straight to object storage.
 *
 * The API starts an S3 multipart upload and signs a URL for each part; the
 * browser PUTs the parts to storage, a few at a time, and asks the API to
 * finish. A part that fails is sent again on its own, so a dropped
 * connection costs one part, not the whole file. See
 * backend/app/services/multipart_uploads.py.
 */
import { apiFetch } from '../apiClient';

/** Files larger than this go up in parts; smaller ones use the regular upload. */
export const MULTIPART_THRESHOLD = 24 * 1024 * 1024;

const PARALLEL_PARTS = 4;
const URLS_PER_REQUEST = 20;
const RETRY_DELAYS_MS = [1000, 3000, 8000];

interface StartedUpload {
  upload: string;
  part_size: number;
  part_count: number;
}

export interface MultipartFields {
  folder_id?: string;
  title?: string;
}

class PartError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

const base = (orgId: string) => `/organizations/${orgId}/media/uploads`;
const post = (body: unknown) => ({ method: 'POST', body: JSON.stringify(body) });
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** PUT one part to its signed URL; resolves with the part's ETag. */
function putPart(url: string, body: Blob, onLoaded: (bytes: number) => void): Promise<string> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', url);
    xhr.upload.onprogress = (e) => onLoaded(e.loaded);
    xhr.onload = () => {
      if (xhr.status < 200 || xhr.status >= 300) {
        reject(new PartError(`Storage refused a part of the file (HTTP ${xhr.status}).`, xhr.status));
        return;
      }
      const etag = xhr.getResponseHeader('ETag');
      if (!etag) {
        // On AWS the bucket's CORS rules must expose ETag to the browser.
        reject(new PartError('Storage did not confirm a part of the file (no ETag).', 0));
        return;
      }
      resolve(etag);
    };
    xhr.onerror = () => reject(new PartError('A part of the file could not be sent.', 0));
    xhr.send(body);
  });
}

/** Upload ``file`` in parts; resolves with the new media's id. */
export async function uploadMediaInParts(
  orgId: string,
  file: File,
  fields: MultipartFields,
  onProgress: (fraction: number) => void,
): Promise<{ media_id: string }> {
  const started = await apiFetch<StartedUpload>(
    base(orgId),
    post({ filename: file.name, content_type: file.type || null, size: file.size }),
  );
  const { upload, part_size: partSize, part_count: partCount } = started;
  const loaded = new Array<number>(partCount).fill(0);
  const etags = new Array<string>(partCount);
  const report = () => onProgress(Math.min(1, loaded.reduce((a, b) => a + b, 0) / file.size));

  // Signed URLs, fetched a batch at a time as the parts need them.
  const batches = new Map<number, Promise<Record<string, string>>>();
  const urlFor = async (part: number, fresh = false): Promise<string> => {
    if (fresh) {
      const one = await apiFetch<{ urls: Record<string, string> }>(`${base(orgId)}/parts`, post({ upload, part_numbers: [part] }));
      return one.urls[String(part)];
    }
    const batch = Math.floor((part - 1) / URLS_PER_REQUEST);
    if (!batches.has(batch)) {
      const first = batch * URLS_PER_REQUEST + 1;
      const numbers = Array.from({ length: Math.min(URLS_PER_REQUEST, partCount - first + 1) }, (_, i) => first + i);
      batches.set(batch, apiFetch<{ urls: Record<string, string> }>(`${base(orgId)}/parts`, post({ upload, part_numbers: numbers }))
        .then((r) => r.urls));
    }
    return (await batches.get(batch)!)[String(part)];
  };

  const sendPart = async (part: number) => {
    const start = (part - 1) * partSize;
    const body = file.slice(start, Math.min(start + partSize, file.size));
    let fresh = false;
    for (let attempt = 0; ; attempt++) {
      try {
        const url = await urlFor(part, fresh);
        etags[part - 1] = await putPart(url, body, (bytes) => { loaded[part - 1] = bytes; report(); });
        loaded[part - 1] = body.size;
        report();
        return;
      } catch (e) {
        loaded[part - 1] = 0;
        if (attempt >= RETRY_DELAYS_MS.length) throw e;
        // A signed URL that has expired is refused with 403: sign this part again.
        fresh = e instanceof PartError && e.status === 403;
        await sleep(RETRY_DELAYS_MS[attempt]);
      }
    }
  };

  let next = 1;
  const worker = async () => {
    while (next <= partCount) {
      const part = next++;
      await sendPart(part);
    }
  };

  try {
    await Promise.all(Array.from({ length: Math.min(PARALLEL_PARTS, partCount) }, worker));
  } catch (e) {
    // Let storage drop what arrived; the nightly clean-up would otherwise.
    void apiFetch(`${base(orgId)}/abort`, post({ upload })).catch(() => {});
    throw e;
  }

  return apiFetch<{ media_id: string }>(`${base(orgId)}/complete`, post({
    upload,
    parts: etags.map((etag, i) => ({ part_number: i + 1, etag })),
    ...fields,
  }));
}
