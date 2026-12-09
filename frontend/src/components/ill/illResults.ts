/** What to look for in an interlibrary loan search, and narrowing and
 *  ordering what it found. */
import type { IllAvailability, IllHolding, IllQuery, IllTitle } from '../../lib/api/ill';

const FIELDS = ['q', 'title', 'author', 'subject', 'isbn'] as const;

/** What to look for, as a page's address has it. */
export const queryOf = (params: URLSearchParams): IllQuery =>
  Object.fromEntries(FIELDS.map((f) => [f, params.get(f) ?? ''])) as unknown as IllQuery;

export const paramsOf = (query: IllQuery): Record<string, string> =>
  Object.fromEntries(FIELDS.map((f) => [f, query[f].trim()]).filter(([, v]) => v));

export type IllSort = 'best' | 'title' | 'author' | 'newest' | 'most';
export const ILL_SORTS: { value: IllSort; label: string }[] = [
  { value: 'best', label: 'Best match' },
  { value: 'title', label: 'Title' },
  { value: 'author', label: 'Author' },
  { value: 'newest', label: 'Newest first' },
  { value: 'most', label: 'Most libraries' },
];

export interface IllFilters {
  available: boolean;
  formats: string[];
  libraries: string[];
  authors: string[];
  subjects: string[];
  from: string;
  to: string;
  words: string;
}
export const NO_FILTERS: IllFilters = {
  available: false, formats: [], libraries: [], authors: [], subjects: [], from: '', to: '', words: '',
};

export const NO_AUTHOR = 'No author given';
export const authorOf = (t: IllTitle) => t.author || NO_AUTHOR;

/** The holdings left once narrowed to some libraries, and to copies that are in. */
export function holdingsOf(t: IllTitle, f: IllFilters): IllHolding[] {
  return t.holdings.filter((h) =>
    (!f.libraries.length || f.libraries.includes(h.library)) && (!f.available || h.status === 'available'));
}

/** Whether a copy is in isn't known, but could be: it is in the shared catalog, and its system wasn't asked. */
export const isUnchecked = (h: IllHolding) => !h.checked && h.status === 'unknown';

const ORDER: Record<IllAvailability, number> = { available: 0, unknown: 1, out: 2, not_lent: 3 };

/** A title, with what its libraries' systems say now (``now``) where they weren't asked before. */
export function withChecked(t: IllTitle, now: IllHolding[] | undefined): IllTitle {
  if (!now?.some((h) => h.checked)) return t;
  const said = new Map(now.map((h) => [h.library_id, h]));
  const holdings = t.holdings.map((h) => (h.checked ? h : said.get(h.library_id) ?? h))
    .sort((a, b) => ORDER[a.status] - ORDER[b.status]);
  return { ...t, holdings, available_at: holdings.filter((h) => h.status === 'available').length };
}

const YEAR = /^\d{1,4}$/;
const plain = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/** Whether ``t`` is left, leaving out of account the ``except`` filter, whose
 *  own choices are counted. */
export function isLeft(t: IllTitle, f: IllFilters, except?: keyof IllFilters): boolean {
  const g = except ? { ...f, [except]: NO_FILTERS[except] } : f;
  if (g.formats.length && !g.formats.includes(t.format_label)) return false;
  if (g.authors.length && !g.authors.includes(authorOf(t))) return false;
  if (g.subjects.length && !t.subjects.some((s) => g.subjects.includes(s))) return false;
  // A title is out in the years its libraries' editions are.
  if (YEAR.test(g.from) && (t.year == null || t.year < Number(g.from))) return false;
  if (YEAR.test(g.to) && ((t.first_year ?? t.year) == null || (t.first_year ?? t.year)! > Number(g.to))) return false;
  if (g.words.trim()) {
    const all = plain([t.title, t.subtitle, t.author].filter(Boolean).join(' '));
    if (!plain(g.words).split(/\s+/).filter(Boolean).every((w) => all.includes(w))) return false;
  }
  return holdingsOf(t, g).length > 0;
}

export interface Bucket { value: string; count: number }

/** How many of ``titles`` each value has, most first. */
export function count(titles: IllTitle[], values: (t: IllTitle) => string[], most = 12): Bucket[] {
  const counts = new Map<string, number>();
  for (const t of titles) for (const v of new Set(values(t))) counts.set(v, (counts.get(v) ?? 0) + 1);
  return [...counts].map(([value, n]) => ({ value, count: n }))
    .sort((a, b) => b.count - a.count || a.value.localeCompare(b.value))
    .slice(0, most);
}

const sortTitle = (t: IllTitle) => t.title.replace(/^(the|an?)\s+/i, '');

export function sorted(titles: IllTitle[], sort: IllSort): IllTitle[] {
  const by: Record<Exclude<IllSort, 'best'>, (a: IllTitle, b: IllTitle) => number> = {
    title: (a, b) => sortTitle(a).localeCompare(sortTitle(b)),
    author: (a, b) => Number(!a.author) - Number(!b.author) || (a.author ?? '').localeCompare(b.author ?? ''),
    newest: (a, b) => (b.year ?? -1) - (a.year ?? -1),
    most: (a, b) => b.libraries - a.libraries,
  };
  return sort === 'best' ? titles : [...titles].sort(by[sort]);
}

export const AVAILABILITY_LABELS: Record<IllAvailability, string> = {
  available: 'In',
  out: 'Checked out',
  not_lent: 'Not lent',
  unknown: 'May be in',
};
