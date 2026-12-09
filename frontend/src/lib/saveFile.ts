/** Have the browser save ``blob`` as a file. */
export function saveFile(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  // Once the browser has taken it.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
