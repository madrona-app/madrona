/**
 * FocusRescue — the app's last resort when focus is lost.
 *
 * When the element that has focus leaves the page, focus goes to the document
 * itself: a keyboard user's next Tab starts from the top of the page, and a
 * screen reader is left nowhere. It happens when a row goes once its action is
 * done (a request cancelled, a patron signed out, an entry removed), or when a
 * confirmation closes onto the button that opened it and that button has gone.
 *
 * Components that know where focus belongs put it there themselves
 * (lib/focusWhenLost.ts), and a change of page is the RouteAnnouncer's. If,
 * a moment later, focus is still lost, this puts it on the heading of the
 * section the lost element was in (or the page's main heading), so the next
 * Tab continues from there.
 *
 * Inside an open dialog the element that opened it stays the one remembered,
 * so a dialog that closes onto a removed button sends focus to that button's
 * section, not to the top of the page.
 */
import { useEffect, useRef } from 'react';
import { useLocation } from 'react-router-dom';
import { focusIsLost, rescueTarget } from '../lib/focusWhenLost';

/** Long enough for components' own effects to have put focus somewhere. */
const RESCUE_DELAY_MS = 150;
/** A change of page is the RouteAnnouncer's, for as long as it waits. */
const NAVIGATION_GRACE_MS = 3000;

export function FocusRescue() {
  const { pathname } = useLocation();
  const pathChangedAt = useRef(0);
  const firstPath = useRef(pathname);
  useEffect(() => {
    if (pathname !== firstPath.current) pathChangedAt.current = Date.now();
  }, [pathname]);

  useEffect(() => {
    let last: HTMLElement | null = null;
    let ancestors: HTMLElement[] = [];
    let timer: ReturnType<typeof setTimeout> | undefined;

    const remember = (event: FocusEvent) => {
      const el = event.target;
      if (!(el instanceof HTMLElement) || el === document.body) return;
      // In a dialog, keep what opened it: that is where focus returns.
      if (el.closest('[aria-modal="true"]') && last?.isConnected) return;
      last = el;
      ancestors = [];
      for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) ancestors.push(a);
    };
    const lost = () => !!last && !last.isConnected && focusIsLost()
      && Date.now() - pathChangedAt.current >= NAVIGATION_GRACE_MS;
    const rescue = () => {
      if (!lost()) return;
      const target = rescueTarget(ancestors);
      last = null;
      if (!target) return;
      if (!target.hasAttribute('tabindex') && !target.matches('a[href], button, input, select, textarea')) {
        target.setAttribute('tabindex', '-1');
      }
      target.focus();
    };
    const observer = new MutationObserver(() => {
      if (!lost()) return;
      clearTimeout(timer);
      timer = setTimeout(rescue, RESCUE_DELAY_MS);
    });
    document.addEventListener('focusin', remember);
    observer.observe(document.body, { childList: true, subtree: true });
    return () => {
      document.removeEventListener('focusin', remember);
      observer.disconnect();
      clearTimeout(timer);
    };
  }, []);

  return null;
}
