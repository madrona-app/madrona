/**
 * A promise the test settles itself.
 *
 * Use it to hold a mocked request open while asserting on a loading state,
 * then settle it before the test ends. Don't resolve on a real-time
 * setTimeout instead: the test finishes first, and the component's handler
 * then runs during the next test (calling its mocks) or after the file's
 * DOM is torn down, where React's `window` read fails the whole run with
 * "ReferenceError: window is not defined".
 *
 * @example
 *   const request = deferred();
 *   vi.mocked(apiFetch).mockReturnValue(request.promise);
 *   // ...submit, assert the loading state...
 *   await act(async () => request.resolve({}));
 */
export function deferred<T = unknown>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}
