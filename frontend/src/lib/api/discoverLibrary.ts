/**
 * The Library public catalog in the Discover portal (anonymous).
 * Backed by backend/app/fastapi_app/routers/discover_library.py.
 */
import { apiFetch, buildQueryString } from './_utils';
import type { LibraryFacets, LibrarySort } from './library';

export interface PublicLibraryRecordSummary {
  bib_record_id: string;
  title: string;
  subtitle: string | null;
  statement_of_responsibility: string | null;
  record_type: string;
  edition: string | null;
  place: string | null;
  publisher: string | null;
  date_display: string | null;
  cover_url: string | null;
  /** Copies in holdings shown to the public (withdrawn copies are not counted). */
  copies: number;
  available: number;
}

export interface PublicLibrarySearch {
  items: PublicLibraryRecordSummary[];
  total: number;
  limit: number;
  offset: number;
  /** Counts for the current results; null when the search index is not available. */
  facets: LibraryFacets | null;
}

export interface PublicLibraryItem {
  copy_number: string | null;
  enumeration: string | null;
  chronology: string | null;
  /** Where the copy is shelved: its own location, else its holding's. */
  location: string | null;
  /** Where the copy is for now, when elsewhere: on display, at the bindery. */
  temporary_location: string | null;
  /** The copy's call number, else its holding's, else the record's. */
  call_number: string | null;
  /** What the copy is: "Audio CD", "Braille volume". */
  material_type: string | null;
  status: string;
  status_label: string;
  /** What a reader needs to know to use the copy: "Library use only", "Restricted access". */
  restrictions: string[];
  /** Published photographs of this copy: its binding, bookplate, inscriptions. */
  images: PublicLibraryImage[];
  /** Only where patrons may request copies or place holds from the catalog:
   * the copy's id; and, for requests, whether it is on the shelf to request. */
  item_id?: string;
  requestable?: boolean;
}

export interface PublicLibraryHolding {
  location: string | null;
  call_number: string | null;
  holdings_statement: string | null;
  public_note: string | null;
  items: PublicLibraryItem[];
}

export interface PublicLibraryImage {
  url: string;
  thumbnail_url: string | null;
  caption: string | null;
  alt_text: string | null;
  usage_type: string | null;
}

/** A note about the library's copy the public may see (never a staff-only one). */
export interface PublicCopyNote {
  note_type: string;
  label: string;
  text: string;
  /** Which copy or part it is about, when it is not the whole. */
  applies_to: string | null;
}

export interface PublicLibraryRecord extends Omit<PublicLibraryRecordSummary, 'cover_url' | 'copies' | 'available'> {
  extent: string | null;
  series_statement: string | null;
  language: string | null;
  isbn: string | null;
  issn: string | null;
  lccn: string | null;
  oclc_number: string | null;
  call_number: string | null;
  format_notes: string | null;
  notes: string | null;
  names: { heading: string; role: string }[];
  subjects: string[];
  holdings: PublicLibraryHolding[];
  copy_notes: PublicCopyNote[];
  images: PublicLibraryImage[];
  /** Signed-in patrons may request copies for the reading room here (routers/discover_library_patron.py). */
  requests_enabled?: boolean;
  /** Signed-in patrons may place holds here. */
  holds_enabled?: boolean;
}

export interface PublicLibraryQuery {
  q?: string;
  record_type?: string[];
  language?: string[];
  subject?: string[];
  name?: string[];
  location?: string[];
  year_from?: number;
  year_to?: number;
  available?: boolean;
  sort?: LibrarySort;
  limit?: number;
  offset?: number;
}

const base = (orgSlug: string) => `/discover/${encodeURIComponent(orgSlug)}/library`;

export function searchPublicLibrary(orgSlug: string, params: PublicLibraryQuery): Promise<PublicLibrarySearch> {
  return apiFetch(`${base(orgSlug)}/search${buildQueryString(params)}`, { skipAuth: true });
}

export function getPublicLibraryRecord(orgSlug: string, recordId: string): Promise<PublicLibraryRecord> {
  return apiFetch(`${base(orgSlug)}/records/${encodeURIComponent(recordId)}`, { skipAuth: true });
}
