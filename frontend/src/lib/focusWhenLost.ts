/**
 * When the element that has focus is removed from the page, focus goes to the
 * page itself, and keyboard and screen reader users lose their place: the next
 * Tab starts from wherever the browser decides. That happens whenever a button
 * opens a form in its own place, a form closes, or a control disappears once
 * it has done its work (a last renewal, a list emptied).
 *
 * These helpers put focus somewhere sensible in those moments, and only then:
 * they never move focus away from where someone has put it.
 */
import { useEffect, useRef } from 'react';

/** Whether focus has gone to the page because what had it was removed. */
export function focusIsLost(): boolean {
  const active = document.activeElement;
  return !active || active === document.body || !active.isConnected;
}

/** Focus ``el``, if focus is lost. */
export function focusIfLost(el: HTMLElement | null | undefined): void {
  if (el && el.isConnected && focusIsLost()) el.focus();
}

/** The first field of a form or area someone fills in. */
export function firstField(root: HTMLElement | null | undefined): HTMLElement | null {
  return root?.querySelector<HTMLElement>(
    'input:not([type=hidden]):not([disabled]), select:not([disabled]), textarea:not([disabled])',
  ) ?? null;
}

/**
 * Each time ``stage`` changes after the first render (a button became its form,
 * the form closed, or gave way to what it did), focus what ``target`` returns,
 * if focus was lost by the change. A stage that was ``undefined`` was still
 * loading: what loads first took nothing away.
 */
export function useFocusWhenLost(stage: unknown, target: () => HTMLElement | null | undefined): void {
  const seen = useRef(stage);
  // After every render, cheaply: only a change of stage does anything.
  useEffect(() => {
    if (Object.is(seen.current, stage)) return;
    const loading = seen.current === undefined;
    seen.current = stage;
    if (!loading) focusIfLost(target());
  });
}

const SECTION = 'section, [role="region"], main, form, article, fieldset, [role="group"]';

function headingOf(el: HTMLElement): HTMLElement | null {
  const labelledBy = el.getAttribute('aria-labelledby');
  if (labelledBy) {
    const named = document.getElementById(labelledBy.split(/\s+/)[0]);
    if (named && /^H[1-6]$/.test(named.tagName)) return named;
  }
  if (el.matches(SECTION)) return el.querySelector<HTMLElement>('h1, h2, h3, h4, h5, h6');
  return null;
}

/** Where focus goes: the heading of the nearest section still on the page. */
export function rescueTarget(ancestors: HTMLElement[]): HTMLElement | null {
  const near = ancestors.find((a) => a.isConnected);
  for (let el: HTMLElement | null = near ?? null; el && el !== document.body; el = el.parentElement) {
    const heading = headingOf(el);
    if (heading) return heading;
  }
  const main = document.querySelector<HTMLElement>('main');
  return main?.querySelector<HTMLElement>('h1') ?? main ?? null;
}
