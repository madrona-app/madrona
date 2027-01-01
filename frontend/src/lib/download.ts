import { apiFetch } from './apiClient';

/** Save a file the browser already holds. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

/** The file name in a Content-Disposition header, in any script. */
export function filenameFromHeader(header: string | null): string | null {
  const encoded = header?.match(/filename\*=UTF-8''([^;\s]+)/i)?.[1];
  if (encoded) {
    try {
      return decodeURIComponent(encoded);
    } catch {
      // Not valid encoding: use the plain name.
    }
  }
  return header?.match(/filename="([^"]+)"/i)?.[1] ?? header?.match(/filename=([^;"\s]+)/i)?.[1] ?? null;
}

/**
 * Ask the API to make a file, and save it under the name the API gives it.
 *
 * Use this and not fetch(): the API refuses a POST without the token apiFetch
 * sends, and apiFetch turns its errors into a message that can be shown.
 */
export async function downloadFromApi(path: string, body: unknown, fallbackName: string): Promise<void> {
  let filename: string | null = null;
  const file = await apiFetch<Blob>(path, {
    method: 'POST',
    body: JSON.stringify(body),
    onResponse: (response) => {
      filename = filenameFromHeader(response.headers.get('Content-Disposition'));
    },
  });
  saveBlob(file, filename ?? fallbackName);
}

/**
 * downloadWithFilename - Fetch a URL and trigger a browser download with a
 * chosen filename, falling back to opening the URL in a new tab on failure.
 *
 * Shared by the Media app's detail page and the inline download action in the
 * Collections object workspace so both behave identically.
 */
export async function downloadWithFilename(url: string, filename: string): Promise<void> {
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error('Download failed');
    saveBlob(await response.blob(), filename);
  } catch (error) {
    window.open(url, '_blank');
    throw error;
  }
}
