/**
 * DocumentTitleFromHeading — names each page in the browser's title by its
 * main heading, as "Loans · Library · Madrona", so tabs, history and what a
 * screen reader announces on arriving say which page this is (WCAG 2.4.2).
 *
 * A layout route: it renders its pages (Outlet) and follows the heading as a
 * page loads and changes, a record's title arriving after its data, say. A
 * heading holding more than the page's name gives the name in
 * data-page-title.
 * Leaving its routes puts back the title there was before.
 */
import { useEffect } from 'react';
import { Outlet, useLocation } from 'react-router-dom';

export default function DocumentTitleFromHeading({ suffix }: { suffix: string }) {
  const { pathname } = useLocation();

  useEffect(() => {
    const before = document.title;
    return () => { document.title = before; };
  }, []);

  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      const heading = document.querySelector<HTMLElement>('main h1') ?? document.querySelector<HTMLElement>('h1');
      // A heading may say what to call the page (data-page-title), when it
      // holds more than its name: a record's title and its type, say.
      const name = (heading?.dataset.pageTitle ?? heading?.textContent)?.replace(/\s+/g, ' ').trim();
      // A heading that is the suffix's own first part (the Library app's
      // front page, "Library") isn't said twice.
      const title = name && !`${suffix} ·`.startsWith(`${name} ·`) ? `${name} · ${suffix}` : suffix;
      if (document.title !== title) document.title = title;
    };
    update();
    const observer = new MutationObserver(() => {
      if (!frame) frame = requestAnimationFrame(update);
    });
    observer.observe(document.body, { subtree: true, childList: true, characterData: true });
    return () => {
      observer.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
  }, [pathname, suffix]);

  return <Outlet />;
}
