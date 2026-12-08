/**
 * From a library's catalog to interlibrary loan's (in Bridge): what the
 * library doesn't have, or hasn't got in, is looked for in other libraries.
 */

/** What to look for: the fields of interlibrary loan's search. */
export interface LookFor { q?: string; title?: string; author?: string }

const MOST = 300; // characters, in routers/ill_search.py

const at = (path: string, params: Record<string, string | undefined>) => {
  const said = new URLSearchParams(
    Object.entries(params).map(([k, v]) => [k, (v ?? '').trim().slice(0, MOST)]).filter(([, v]) => v),
  ).toString();
  return said ? `${path}?${said}` : path;
};

/** Where readers look, and ask for what they find (pages/borrow). */
export const borrowPath = (orgSlug: string, look: LookFor = {}) => at(`/borrow/${orgSlug}`, { ...look });

/** Where staff do (pages/bridge/ill); for one of the library's patrons, if ``patron`` is said. */
export const illSearchPath = (orgId: string, look: LookFor = {}, patron?: string) =>
  at(`/organizations/${orgId}/bridge/ill/search`, { ...look, patron });

/**
 * What finds a record in other libraries' catalogs. Any edition will do, so
 * not its ISBN; and not every catalog has an author's dates ("Morrison, Toni,
 * 1931-2019").
 */
export function lookForRecord(record: {
  title: string | null;
  names?: { heading: string | null; role: string }[];
}): LookFor {
  const author = record.names?.find((n) => n.role === 'author')?.heading ?? '';
  return { title: record.title ?? '', author: author.split(',').filter((part) => !/\d/.test(part)).join(',') };
}
