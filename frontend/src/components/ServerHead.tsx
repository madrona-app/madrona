/**
 * ServerHead — takes out the tags the server put in <head> for the page that
 * was loaded, once the visitor goes on to another.
 *
 * A public page (/c/...) arrives with its own title, preview image and
 * canonical address in the HTML, marked data-page-head (backend
 * routers/discover_ssr.py), for what reads a page without running it. The app
 * then changes page without loading one, so they would stay: a phone's Share
 * button uses the canonical address, and would share the first page opened
 * from every page after it. Each page sets what it needs itself.
 *
 * Only the path counts, as for the RouteAnnouncer: a search is the same page.
 */
import { useEffect, useRef } from 'react';
import { useLocation } from 'react-router-dom';

export function ServerHead() {
  const { pathname } = useLocation();
  const loaded = useRef(pathname);

  useEffect(() => {
    if (loaded.current === pathname) return;
    document.head.querySelectorAll('[data-page-head]').forEach((tag) => tag.remove());
  }, [pathname]);

  return null;
}
