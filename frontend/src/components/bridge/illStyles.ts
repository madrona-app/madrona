/** Class names the interlibrary loan pages share. */
import { focusRing } from '../library/libraryStyles';

export { button, focusRing, linkClass } from '../library/libraryStyles';
// Fields' edges are dark enough to see where one is (WCAG 1.4.11).
export const fieldClass = `w-full px-3 py-2 border border-archive/80 rounded-lg bg-parchment text-ink focus-visible:border-bark ${focusRing}`;
