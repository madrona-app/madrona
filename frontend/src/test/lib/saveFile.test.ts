import { afterEach, expect, it, vi } from 'vitest';
import { saveFile } from '../../lib/saveFile';

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

it('has the browser save a file, and lets go of it', () => {
  vi.useFakeTimers();
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
  let saved = '';
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click(this: HTMLAnchorElement) {
    saved = `${this.href} ${this.download}`;
  });
  saveFile(new Blob(['x']), 'x.pdf');
  expect(saved).toBe('blob:x x.pdf');
  expect(document.querySelector('a')).toBeNull();
  vi.advanceTimersByTime(1000);
  expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:x');
});
