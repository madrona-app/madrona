/** Class names the Library's pages share. */
export const focusRing = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
// Fields' edges are dark enough to see where one is (WCAG 1.4.11).
export const fieldClass = `w-full px-3 py-2 min-h-[44px] border border-archive/80 rounded-lg bg-parchment text-ink focus-visible:border-bark ${focusRing}`;
export const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;
// Centred whether they're buttons or links.
const btn = `btn inline-flex items-center justify-center gap-2 min-h-[44px] ${focusRing}`;
export const button = {
  primary: `${btn} btn-primary`,
  secondary: `${btn} btn-secondary`,
  tertiary: `${btn} btn-tertiary`,
};
