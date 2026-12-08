/** Class names the interlibrary loan pages share. */
export const focusRing = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
// Fields' edges are dark enough to see where one is (WCAG 1.4.11).
export const fieldClass = `w-full px-3 py-2 border border-archive/80 rounded-lg bg-parchment text-ink focus-visible:border-bark ${focusRing}`;
export const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;
export const button = {
  primary: `btn btn-primary min-h-[44px] ${focusRing}`,
  secondary: `btn btn-secondary min-h-[44px] ${focusRing}`,
  tertiary: `btn btn-tertiary min-h-[44px] ${focusRing}`,
};
