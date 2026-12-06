/**
 * RouteAnnouncer — says which page has opened when the app changes page
 * without loading one.
 *
 * A screen reader announces a page load by the page's title. When the app
 * changes page itself (a link in the menu, a form that opens what it made), no
 * page loads, so nothing is said, and if the control that had focus went with
 * the old page, focus is left on the document and the next Tab starts from
 * wherever the browser decides.
 *
 * So, when the path changes, this waits for the new page to set its title,
 * then:
 * - if focus was lost, puts it on the page's main heading (or its main
 *   region), which a screen reader reads, and from where Tab continues;
 * - otherwise, where focus is still somewhere (a menu link, a field the page
 *   chose), leaves it there and reads the title out in a polite live region.
 *
 * Only the path counts: a page that changes its query string (a search, a
 * filter) says what changed itself.
 */
import { useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { focusIsLost } from '../lib/focusWhenLost';

/** How long to wait for the new page's title before saying the one there is. */
const TITLE_WAIT_MS = 2500;
const POLL_MS = 100;

function mainHeading(): HTMLElement | null {
  const main = document.querySelector<HTMLElement>('main');
  const heading = (main ?? document).querySelector<HTMLElement>('h1');
  if (heading) {
    if (!heading.hasAttribute('tabindex')) heading.setAttribute('tabindex', '-1');
    return heading;
  }
  if (main && !main.hasAttribute('tabindex')) main.setAttribute('tabindex', '-1');
  return main;
}

export function RouteAnnouncer() {
  const { pathname } = useLocation();
  const [said, setSaid] = useState('');
  const seen = useRef(pathname);

  useEffect(() => {
    // The first page is a real page load: the browser has said it.
    if (seen.current === pathname) return;
    seen.current = pathname;
    const before = document.title;
    const started = Date.now();
    let timer: ReturnType<typeof setTimeout>;
    const settle = () => {
      const waited = Date.now() - started >= TITLE_WAIT_MS;
      const titled = document.title && document.title !== before;
      // A page may set its title before its heading arrives with its data.
      const ready = titled && (!focusIsLost() || document.querySelector('main h1, h1'));
      if (!ready && !waited) {
        timer = setTimeout(settle, POLL_MS);
        return;
      }
      const target = focusIsLost() ? mainHeading() : null;
      if (target) {
        target.focus();
        setSaid('');
      } else {
        // Cleared first so the same title said again (a page opened twice) is
        // still a change the live region reads.
        setSaid('');
        timer = setTimeout(() => setSaid(document.title), POLL_MS);
      }
    };
    timer = setTimeout(settle, POLL_MS);
    return () => clearTimeout(timer);
  }, [pathname]);

  return (
    <div role="status" aria-live="polite" aria-atomic="true" className="sr-only" data-testid="route-announcer">
      {said}
    </div>
  );
}
