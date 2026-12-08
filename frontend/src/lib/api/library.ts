/**
 * Library: bibliographic records, holdings and items, the library's own name
 * and subject authorities and shelving locations, and record and item media.
 * Library is its own app with its own data model; none of this reads or
 * writes Collections.
 */
import { apiFetch } from '../apiClient';
import { buildQueryString } from './_utils';

export const RECORD_TYPES = [
  { value: 'book', label: 'Book' },
  { value: 'serial', label: 'Serial' },
  { value: 'pamphlet', label: 'Pamphlet' },
  { value: 'braille', label: 'Braille' },
  { value: 'large_print', label: 'Large print' },
  { value: 'audio', label: 'Audio' },
  { value: 'video', label: 'Video' },
  { value: 'manuscript', label: 'Manuscript' },
  { value: 'other', label: 'Other' },
] as const;
export type RecordType = (typeof RECORD_TYPES)[number]['value'];

/** Where a copy is and what is happening to it. Staff set the first four;
 * circulation sets the rest, and the API refuses them by hand. */
export const ITEM_STATUSES = [
  { value: 'available', label: 'Available', byStaff: true },
  { value: 'in_processing', label: 'In processing', byStaff: true },
  { value: 'missing', label: 'Missing', byStaff: true },
  { value: 'lost', label: 'Lost', byStaff: true },
  { value: 'checked_out', label: 'Checked out', byStaff: false },
  { value: 'in_use', label: 'In use', byStaff: false },
  { value: 'paged', label: 'Paged', byStaff: false },
  { value: 'awaiting_pickup', label: 'Awaiting pickup', byStaff: false },
  { value: 'in_transit', label: 'In transit', byStaff: false },
] as const;
export type ItemStatus = (typeof ITEM_STATUSES)[number]['value'];

/** What holds of a copy whatever its status, each with a date and a reason
 * for staff (models/library.py BibItem says what each means). */
export const ITEM_FLAGS = [
  {
    value: 'withdrawn', label: 'Withdrawn', dateLabel: 'Date withdrawn', reasonLabel: 'Reason withdrawn',
    hint: 'No longer part of the collection. Kept with its history, but left out of the public catalog and harvesting.',
  },
  {
    value: 'damaged', label: 'Damaged', dateLabel: 'Date damage noted', reasonLabel: 'What is damaged',
    hint: 'Needs attention. Shown to staff only.',
  },
  {
    value: 'not_for_loan', label: 'Not for loan', dateLabel: 'Not for loan since', reasonLabel: 'Why not for loan',
    hint: 'Used in the library, never lent. The public catalog says “Library use only”.',
  },
  {
    value: 'restricted', label: 'Restricted', dateLabel: 'Restricted since', reasonLabel: 'Why restricted',
    hint: 'Seen only with permission. The public catalog says “Restricted access”.',
  },
] as const;
export type ItemFlag = (typeof ITEM_FLAGS)[number]['value'];
type ItemFlagFields = { [K in ItemFlag]: boolean }
  & { [K in ItemFlag as `${K}_on`]: string | null }
  & { [K in ItemFlag as `${K}_reason`]: string | null };

export const NAME_ROLES = [
  { value: 'author', label: 'Author' },
  { value: 'editor', label: 'Editor' },
  { value: 'translator', label: 'Translator' },
  { value: 'illustrator', label: 'Illustrator' },
  { value: 'narrator', label: 'Narrator' },
  { value: 'transcriber', label: 'Transcriber' },
  { value: 'compiler', label: 'Compiler' },
  { value: 'contributor', label: 'Contributor' },
  { value: 'publisher', label: 'Publisher' },
  // Provenance: people and bodies connected with the library's own copy.
  { value: 'former_owner', label: 'Former owner' },
  { value: 'donor', label: 'Donor' },
  { value: 'bookseller', label: 'Bookseller' },
  { value: 'binder', label: 'Binder' },
  { value: 'inscriber', label: 'Inscriber' },
  { value: 'annotator', label: 'Annotator' },
  { value: 'autographer', label: 'Signer' },
  { value: 'dedicatee', label: 'Dedicatee' },
  { value: 'other', label: 'Other' },
] as const;
export type NameRole = (typeof NAME_ROLES)[number]['value'];
/** Roles about the library's copy (its history), not about making the work. */
export const PROVENANCE_ROLES: ReadonlySet<string> = new Set([
  'former_owner', 'donor', 'bookseller', 'binder', 'inscriber', 'annotator', 'autographer', 'dedicatee',
]);

/** Notes about the library's own copy: one MARC field each (541, 561, 562, 563, 583). */
export const COPY_NOTE_TYPES = [
  { value: 'provenance', label: 'Provenance', hint: 'Former owners, bookplates, inscriptions and other evidence of who had it (MARC 561).', privateByDefault: false },
  { value: 'binding', label: 'Binding', hint: 'The binding of this copy (MARC 563).', privateByDefault: false },
  { value: 'copy_identification', label: 'Copy identification', hint: 'Marks and annotations that tell this copy from others (MARC 562).', privateByDefault: false },
  { value: 'acquisition', label: 'Source of acquisition', hint: 'Where the library got it, how, when and for how much (MARC 541). Staff only unless you say otherwise.', privateByDefault: true },
  { value: 'action', label: 'Action', hint: 'Conservation, reformatting, review and other work on the copy (MARC 583). Staff only unless you say otherwise.', privateByDefault: true },
] as const;
export type CopyNoteType = (typeof COPY_NOTE_TYPES)[number]['value'];

export const NAME_TYPES = [
  { value: 'personal', label: 'Person' },
  { value: 'corporate', label: 'Organization' },
  { value: 'meeting', label: 'Meeting or conference' },
  { value: 'family', label: 'Family' },
] as const;
export type NameType = (typeof NAME_TYPES)[number]['value'];

export const SUBJECT_TYPES = [
  { value: 'topical', label: 'Topic' },
  { value: 'geographic', label: 'Place' },
  { value: 'genre_form', label: 'Genre or form' },
  { value: 'chronological', label: 'Period' },
  { value: 'name', label: 'Name as subject' },
  { value: 'title', label: 'Title as subject' },
] as const;
export type SubjectType = (typeof SUBJECT_TYPES)[number]['value'];

export const SUBJECT_VOCABULARIES = [
  { value: 'lcsh', label: 'LCSH' },
  { value: 'lcgft', label: 'LCGFT' },
  { value: 'mesh', label: 'MeSH' },
  { value: 'fast', label: 'FAST' },
  { value: 'local', label: 'Local' },
  { value: 'other', label: 'Other' },
] as const;
export type SubjectVocabulary = (typeof SUBJECT_VOCABULARIES)[number]['value'];

export const RECORD_MEDIA_USAGE_TYPES = [
  { value: 'cover', label: 'Cover' },
  { value: 'title_page', label: 'Title page' },
  { value: 'page', label: 'Page' },
  { value: 'spine', label: 'Spine' },
  { value: 'other', label: 'Other' },
];

export const ITEM_MEDIA_USAGE_TYPES = [
  { value: 'binding', label: 'Binding' },
  { value: 'bookplate', label: 'Bookplate' },
  { value: 'inscription', label: 'Inscription' },
  { value: 'condition', label: 'Condition' },
  { value: 'spine', label: 'Spine' },
  { value: 'other', label: 'Other' },
];

const labelFrom = (list: readonly { value: string; label: string }[], value: string | null | undefined) =>
  list.find((o) => o.value === value)?.label ?? value ?? '';
export const recordTypeLabel = (v: string | null | undefined) => labelFrom(RECORD_TYPES, v);
export const itemStatusLabel = (v: string | null | undefined) => labelFrom(ITEM_STATUSES, v);
export const nameRoleLabel = (v: string | null | undefined) => labelFrom(NAME_ROLES, v);
export const itemMediaUsageLabel = (v: string | null | undefined) => labelFrom(ITEM_MEDIA_USAGE_TYPES, v);
export const copyNoteTypeLabel = (v: string | null | undefined) => labelFrom(COPY_NOTE_TYPES, v);
export const copyNotePrivateByDefault = (v: CopyNoteType) =>
  COPY_NOTE_TYPES.find((t) => t.value === v)?.privateByDefault ?? false;
export const nameTypeLabel = (v: string | null | undefined) => labelFrom(NAME_TYPES, v);
export const subjectTypeLabel = (v: string | null | undefined) => labelFrom(SUBJECT_TYPES, v);
export const vocabularyLabel = (v: string | null | undefined) => labelFrom(SUBJECT_VOCABULARIES, v);

export type BibItem = ItemFlagFields & {
  item_id: string;
  holding_id: string;
  /** The copy's own shelving location, when shelved apart from its holding (null: the holding's). */
  location_id: string | null;
  location_name: string | null;
  location_code: string | null;
  /** Where the copy is for now: on display, at the bindery. */
  temporary_location_id: string | null;
  temporary_location_name: string | null;
  temporary_location_code: string | null;
  /** The copy's own call number (null: the holding's). */
  call_number: string | null;
  /** Where the copy is now: its temporary location, else its own, else its holding's. */
  effective_location_id: string | null;
  effective_location_name: string | null;
  effective_location_code: string | null;
  /** The copy's call number, else its holding's. */
  effective_call_number: string | null;
  /** What the copy is (the library's own material types). */
  material_type_id: string | null;
  material_type_name: string | null;
  /** How it lends, and how it lends for now (the library's own loan types). */
  loan_type_id: string | null;
  loan_type_name: string | null;
  temporary_loan_type_id: string | null;
  temporary_loan_type_name: string | null;
  /** How it lends now: its loan type for now, else its own. */
  effective_loan_type_id: string | null;
  effective_loan_type_name: string | null;
  barcode: string | null;
  copy_number: string | null;
  enumeration: string | null;
  chronology: string | null;
  status: ItemStatus;
  /** Since when the status holds. */
  status_changed_at: string | null;
  condition_note: string | null;
  /** What replacing it would cost, as text to the cent: charged when a loan
   * of it is declared lost, if the fine policy charges replacement costs. */
  replacement_cost?: string | null;
  media_count: number;
  created_at: string | null;
  updated_at: string | null;
};

export interface BibHolding {
  holding_id: string;
  bib_record_id: string;
  location_id: string | null;
  /** The shelving location's full path ("Main Library, Reading Room"). */
  location_name: string | null;
  location_code: string | null;
  call_number: string | null;
  holdings_statement: string | null;
  shelving_notes: string | null;
  public_note: string | null;
  staff_note: string | null;
  /** Hidden from the public catalog (the record itself may still be shown). */
  suppressed: boolean;
  items: BibItem[];
  created_at: string | null;
  updated_at: string | null;
}

export interface BibSubject {
  link_id: string;
  subject_id: string;
  heading: string | null;
  subject_type: SubjectType | null;
  vocabulary: SubjectVocabulary | null;
  authority_id: string | null;
  display_order: number;
}

export interface BibName {
  link_id: string;
  name_id: string;
  heading: string | null;
  name_type: NameType | null;
  dates: string | null;
  role: NameRole;
  display_order: number;
}

export interface LibraryName {
  name_id: string;
  name_type: NameType;
  heading: string;
  dates: string | null;
  variant_forms: string[] | null;
  lcnaf_id: string | null;
  viaf_id: string | null;
  notes: string | null;
  record_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export type LibraryNameInput = Partial<Omit<LibraryName, 'name_id' | 'record_count' | 'created_at' | 'updated_at'>>;

export interface LibrarySubject {
  subject_id: string;
  heading: string;
  subject_type: SubjectType;
  vocabulary: SubjectVocabulary;
  authority_id: string | null;
  notes: string | null;
  record_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export type LibrarySubjectInput = Partial<Omit<LibrarySubject, 'subject_id' | 'record_count' | 'created_at' | 'updated_at'>>;

export interface ShelvingLocation {
  location_id: string;
  parent_id: string | null;
  name: string;
  code: string | null;
  /** Ancestors and the location itself: "Main Library, Reading Room, Range 3". */
  path: string;
  depth: number;
  notes: string | null;
  is_active: boolean;
  sort_order: number;
  holding_count: number;
  /** Copies whose own or temporary location this is. */
  item_count: number;
  child_count: number;
  created_at: string | null;
  updated_at: string | null;
}

/** The library's own lists: what a copy is, how it lends, and what kind of
 * patron someone is. */
export type LibraryTypeKind = 'material-types' | 'loan-types' | 'patron-categories';

/** A material type, a loan type or a patron category. */
export interface LibraryType {
  id: string;
  name: string;
  code: string | null;
  description: string | null;
  /** Offered when describing a copy (or registering a patron). */
  is_active: boolean;
  sort_order: number;
  /** Types: copies that have it (a loan type: as theirs or for now). */
  item_count?: number;
  /** Patron categories: patrons in it. */
  patron_count?: number;
  /** Patron categories: months a registration lasts; null, it does not end. */
  registration_months?: number | null;
  /** Patron categories: its patrons belong to the library or its parent
   * organization, internal users in the reading-room statistics. */
  associated?: boolean;
  /** Patron categories: holds its patrons may have open at once; null, no limit. */
  max_holds?: number | null;
  created_at: string | null;
  updated_at: string | null;
}

export type LibraryTypeInput = Partial<
  Pick<
    LibraryType,
    'name' | 'code' | 'description' | 'is_active' | 'sort_order' | 'registration_months' | 'associated' | 'max_holds'
  >
>;

/** Expired: the registration ended before today. */
export type PatronStatus = 'current' | 'expired';

/** A patron as the list shows them: enough to find someone, not their address. */
export interface LibraryPatronSummary {
  patron_id: string;
  card_number: string | null;
  family_name: string;
  given_names: string | null;
  /** "Family, Given". */
  display_name: string;
  email: string | null;
  category_id: string | null;
  category_name: string | null;
  registered_on: string | null;
  /** Null: the registration does not end. */
  expires_on: string | null;
  status: PatronStatus;
  /** A block is in force today: they cannot place requests or be handed anything. */
  blocked: boolean;
}

export interface LibraryPatron extends LibraryPatronSummary {
  phone: string | null;
  address: string | null;
  affiliation: string | null;
  research_topic: string | null;
  identity_checked_on: string | null;
  rules_accepted_on: string | null;
  /** Staff notes; never shown to the patron. */
  notes: string | null;
  /** How long a renewal adds: the category's registration period, if any. */
  category_registration_months: number | null;
  /** They have a PIN, for the public catalog and self-check machines (never the PIN itself). */
  pin_set: boolean;
  pin_set_at: string | null;
  /** After too many wrong PINs: locked until then. */
  pin_locked_until: string | null;
  /** Their linked account at the library's sign-in service, if any (its id there is never shown). */
  sign_in_service?: { issuer: string; linked_at: string | null; last_used_at: string | null } | null;
  created_at: string | null;
  updated_at: string | null;
}

export type LibraryPatronInput = Partial<Record<
  | 'card_number' | 'family_name' | 'given_names' | 'email' | 'phone' | 'address' | 'affiliation'
  | 'research_topic' | 'category_id' | 'registered_on' | 'expires_on' | 'identity_checked_on'
  | 'rules_accepted_on' | 'notes',
  string | null
>>;

export interface LibraryPatronList {
  items: LibraryPatronSummary[];
  total: number;
  limit: number;
  offset: number;
}

/** A block today: in force, not started yet, past its last day, or lifted. */
export type PatronBlockState = 'in_force' | 'upcoming' | 'ended' | 'lifted';

export interface LibraryPatronBlock {
  block_id: string;
  patron_id: string;
  /** Why, for staff only. */
  reason: string;
  /** What the patron is told. */
  message: string | null;
  starts_on: string;
  /** Null: until it is lifted. */
  ends_on: string | null;
  state: PatronBlockState;
  lifted_at: string | null;
  lifted_by: string | null;
  lift_reason: string | null;
  created_at: string | null;
  created_by: string | null;
  updated_at: string | null;
}

export type LibraryPatronBlockInput = Partial<Record<'reason' | 'message' | 'starts_on' | 'ends_on', string | null>>;

/** A reading-room request's course: to fetch, at the desk, in use, then finished or cancelled. */
export type LibraryRequestStatus = 'pending' | 'on_hold' | 'in_use' | 'completed' | 'cancelled';

export interface LibraryRequestPatron {
  patron_id: string;
  display_name: string;
  card_number: string | null;
  expires_on: string | null;
  status: PatronStatus;
  /** A block is in force today: they cannot be handed anything. */
  blocked: boolean;
}

/** The requested copy, and where to find it. */
export interface LibraryRequestItem {
  item_id: string;
  holding_id: string;
  bib_record_id: string;
  title: string;
  statement_of_responsibility: string | null;
  barcode: string | null;
  copy_number: string | null;
  enumeration: string | null;
  chronology: string | null;
  /** Its own call number, else its holding's. */
  call_number: string | null;
  /** Where it is now: its temporary location, else where it is shelved. */
  location_id: string | null;
  location_path: string | null;
  status: ItemStatus;
  restricted: boolean;
  not_for_loan: boolean;
}

/** One time the copy was handed to the researcher, until it was taken back. */
export interface LibraryRequestUse {
  use_id: string;
  issued_at: string;
  issued_by: string | null;
  returned_at: string | null;
  returned_by: string | null;
}

export interface LibraryRequest {
  request_id: string;
  status: LibraryRequestStatus;
  status_label: string;
  /** The day the researcher wants it; null, as soon as it can be fetched. */
  needed_on: string | null;
  notes: string | null;
  cancel_reason: string | null;
  /** Null once the patron (or the copy) has been deleted. */
  patron: LibraryRequestPatron | null;
  item: LibraryRequestItem | null;
  /** The patron asked for it in the public catalog; no staff member placed it. */
  placed_online: boolean;
  created_at: string;
  created_by: string | null;
  delivered_at: string | null;
  closed_at: string | null;
  closed_by: string | null;
  use_count: number;
  in_use_since: string | null;
  /** Only on a single request. */
  uses?: LibraryRequestUse[];
}

export interface LibraryRequestList {
  items: LibraryRequest[];
  total: number;
  limit: number;
  offset: number;
}

export interface LibraryPagingList {
  items: LibraryRequest[];
  total: number;
  /** Requests needed on or before this day, or on no particular day. */
  through: string;
}

/** The patron by id or card number, the copy by id or barcode. */
export interface LibraryRequestInput {
  patron_id?: string;
  card_number?: string;
  item_id?: string;
  barcode?: string;
  needed_on?: string | null;
  notes?: string | null;
}

export type LibraryRequestStep = 'deliver' | 'issue' | 'return' | 'complete';

/** Checkouts (hand-outs), user days, unique users and usage hours. */
export interface ReadingRoomMeasures {
  checkouts: number;
  /** Each patron once on each day they signed in or were handed something. */
  user_days: number;
  unique_users: number;
  usage_hours: number;
  /** From signing in to signing out, within each day. */
  user_hours: number;
}

export interface ReadingRoomStatistics {
  start: string;
  end: string;
  /** Days run midnight to midnight here. */
  timezone: string;
  totals: ReadingRoomMeasures & {
    days_open: number;
    /** Handed out and not yet back: checkouts, not in the hours. */
    still_out: number;
    sign_ins: number;
    /** Signed in and not yet out: a user day, not in the hours. */
    still_signed_in: number;
    internal_users: number;
    external_users: number;
    registered_users: number;
    new_registrations: number;
    returning_users: number;
    requests_placed: number;
    requests_finished: number;
    requests_cancelled: number;
    checkouts_per_user_day: number | null;
    user_days_per_day_open: number | null;
    user_days_per_user: number | null;
    average_use_minutes: number | null;
    /** A patron's time on a day, over the days timed. */
    average_visit_minutes: number | null;
  };
  by_month: (ReadingRoomMeasures & { month: string })[];
  by_category: (ReadingRoomMeasures & {
    category_id: string | null; category_name: string | null; associated: boolean; patron_deleted: boolean;
  })[];
  by_location: { location_id: string | null; location_path: string | null; copy_deleted: boolean; checkouts: number }[];
  most_used: { bib_record_id: string; title: string; checkouts: number; unique_users: number }[];
}

/** A patron's time in the reading room, from signing in to signing out. */
export interface LibraryVisit {
  visit_id: string;
  /** Null: the patron has since been deleted. */
  patron: LibraryRequestPatron | null;
  signed_in_at: string;
  signed_in_by: string | null;
  signed_out_at: string | null;
  signed_out_by: string | null;
  /** Signed in on an earlier day and never signed out. */
  left_open: boolean;
}

export interface LibraryVisitList {
  items: LibraryVisit[];
  total: number;
  limit: number;
  offset: number;
  /** Everyone signed in and not yet out, whatever the filters. */
  signed_in_now: number;
}

export interface ShelvingLocationInput {
  parent_id?: string | null;
  name?: string;
  code?: string | null;
  notes?: string | null;
  is_active?: boolean;
  sort_order?: number;
}

export interface BibMedia {
  media_id: string;
  is_primary: boolean;
  sort_order: number;
  caption_override: string | null;
  usage_type: string | null;
  filename: string | null;
  media_type: string | null;
  mime_type: string | null;
  title: string | null;
  thumbnail_url: string | null;
  preview_url: string | null;
  url: string | null;
}

export interface BibMediaLinkInput {
  media_id: string;
  is_primary?: boolean;
  sort_order?: number;
  caption_override?: string | null;
  usage_type?: string | null;
}

export interface BibRecordFields {
  record_type: RecordType;
  title: string;
  subtitle: string | null;
  statement_of_responsibility: string | null;
  edition: string | null;
  place: string | null;
  publisher: string | null;
  date_display: string | null;
  date_earliest: number | null;
  date_latest: number | null;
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
  /** Hidden from the public catalog, which shows every other record. */
  suppressed: boolean;
}

export interface BibCopyNote {
  copy_note_id: string;
  bib_record_id: string;
  holding_id: string | null;
  item_id: string | null;
  note_type: CopyNoteType;
  text: string;
  materials_specified: string | null;
  is_private: boolean;
  /** What the note is about: materials specified, else the holding or item it is narrowed to. */
  applies_to: string | null;
  display_order: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface BibCopyNoteInput {
  note_type?: CopyNoteType;
  text?: string;
  materials_specified?: string | null;
  is_private?: boolean;
  holding_id?: string | null;
  item_id?: string | null;
}

/** Fields may be absent when a field-level policy hides them from the caller. */
export interface BibRecord extends Partial<BibRecordFields> {
  bib_record_id: string;
  organization_id: string;
  holding_count: number;
  item_count: number;
  holdings?: BibHolding[];
  subjects?: BibSubject[];
  names?: BibName[];
  copy_notes?: BibCopyNote[];
  created_at?: string | null;
  updated_at?: string | null;
  /** A brief record made at the loan desk, waiting to be catalogued (hidden from the public catalog). */
  needs_cataloging?: boolean;
  _restricted_fields?: string[];
}

/** ``needs_cataloging`` false: a brief record from the loan desk is catalogued now. */
export type BibRecordInput = Partial<BibRecordFields> & { needs_cataloging?: boolean };

export interface BibHoldingInput {
  location_id?: string | null;
  call_number?: string | null;
  holdings_statement?: string | null;
  shelving_notes?: string | null;
  public_note?: string | null;
  staff_note?: string | null;
  suppressed?: boolean;
}

export type BibItemInput = Partial<ItemFlagFields> & {
  location_id?: string | null;
  temporary_location_id?: string | null;
  call_number?: string | null;
  material_type_id?: string | null;
  loan_type_id?: string | null;
  temporary_loan_type_id?: string | null;
  barcode?: string | null;
  copy_number?: string | null;
  enumeration?: string | null;
  chronology?: string | null;
  status?: ItemStatus;
  condition_note?: string | null;
  replacement_cost?: string | null;
};

const lib = (orgId: string) => `/organizations/${orgId}/library`;
const base = (orgId: string) => `${lib(orgId)}/records`;
const json = (method: string, body: unknown) => ({ method, body: JSON.stringify(body) });

export type LibraryFacetName = 'record_type' | 'language' | 'subject' | 'name' | 'location';
export interface LibraryFacetBucket {
  value: string;
  count: number;
}
export type LibraryFacets = Partial<Record<LibraryFacetName, LibraryFacetBucket[]>>;
export type LibrarySort = 'relevance' | 'title' | 'year_desc' | 'year_asc' | 'added';

/** A search of the catalog and its filters; the list and the MARC export take the same. */
export interface LibraryRecordFilters {
  q?: string;
  record_type?: string | string[];
  language?: string[];
  subject?: string[];
  name?: string[];
  location?: string[];
  year_from?: number;
  year_to?: number;
  available?: boolean;
}

export interface LibraryRecordList {
  items: BibRecord[];
  total: number;
  limit: number;
  offset: number;
  /** Counts for the current results; null when the search index is not available. */
  facets?: LibraryFacets | null;
}

export function getBibRecords(
  orgId: string,
  params?: LibraryRecordFilters & { sort?: LibrarySort; limit?: number; offset?: number },
): Promise<LibraryRecordList> {
  return apiFetch(`${base(orgId)}${buildQueryString(params || {})}`);
}

/** Re-index the organization's records from the database. */
export function rebuildLibrarySearchIndex(orgId: string): Promise<{ indexed: number; errors: number }> {
  return apiFetch(`${lib(orgId)}/search-index`, { method: 'POST' });
}

export function getBibRecord(orgId: string, recordId: string): Promise<BibRecord> {
  return apiFetch(`${base(orgId)}/${recordId}`);
}

export function createBibRecord(orgId: string, body: BibRecordInput): Promise<BibRecord> {
  return apiFetch(base(orgId), json('POST', body));
}

export function updateBibRecord(orgId: string, recordId: string, body: BibRecordInput): Promise<BibRecord> {
  return apiFetch(`${base(orgId)}/${recordId}`, json('PATCH', body));
}

export function deleteBibRecord(orgId: string, recordId: string): Promise<{ message: string }> {
  return apiFetch(`${base(orgId)}/${recordId}`, { method: 'DELETE' });
}

export function addBibHolding(orgId: string, recordId: string, body: BibHoldingInput): Promise<BibHolding> {
  return apiFetch(`${base(orgId)}/${recordId}/holdings`, json('POST', body));
}

export function updateBibHolding(
  orgId: string, recordId: string, holdingId: string, body: BibHoldingInput,
): Promise<BibHolding> {
  return apiFetch(`${base(orgId)}/${recordId}/holdings/${holdingId}`, json('PATCH', body));
}

export function deleteBibHolding(orgId: string, recordId: string, holdingId: string): Promise<{ message: string }> {
  return apiFetch(`${base(orgId)}/${recordId}/holdings/${holdingId}`, { method: 'DELETE' });
}

export function addBibItem(
  orgId: string, recordId: string, holdingId: string, body: BibItemInput,
): Promise<BibItem> {
  return apiFetch(`${base(orgId)}/${recordId}/holdings/${holdingId}/items`, json('POST', body));
}

export function updateBibItem(
  orgId: string, recordId: string, holdingId: string, itemId: string, body: BibItemInput,
): Promise<BibItem> {
  return apiFetch(`${base(orgId)}/${recordId}/holdings/${holdingId}/items/${itemId}`, json('PATCH', body));
}

export function deleteBibItem(
  orgId: string, recordId: string, holdingId: string, itemId: string,
): Promise<{ message: string }> {
  return apiFetch(`${base(orgId)}/${recordId}/holdings/${holdingId}/items/${itemId}`, { method: 'DELETE' });
}

export function addBibSubject(orgId: string, recordId: string, subjectId: string): Promise<BibSubject> {
  return apiFetch(`${base(orgId)}/${recordId}/subjects`, json('POST', { subject_id: subjectId }));
}

export function removeBibSubject(orgId: string, recordId: string, linkId: string): Promise<{ message: string }> {
  return apiFetch(`${base(orgId)}/${recordId}/subjects/${linkId}`, { method: 'DELETE' });
}

export function addBibName(
  orgId: string, recordId: string, nameId: string, role: NameRole,
): Promise<BibName> {
  return apiFetch(`${base(orgId)}/${recordId}/names`, json('POST', { name_id: nameId, role }));
}

export function removeBibName(orgId: string, recordId: string, linkId: string): Promise<{ message: string }> {
  return apiFetch(`${base(orgId)}/${recordId}/names/${linkId}`, { method: 'DELETE' });
}

export function addBibCopyNote(orgId: string, recordId: string, body: BibCopyNoteInput): Promise<BibCopyNote> {
  return apiFetch(`${base(orgId)}/${recordId}/copy-notes`, json('POST', body));
}

export function updateBibCopyNote(
  orgId: string, recordId: string, noteId: string, body: BibCopyNoteInput,
): Promise<BibCopyNote> {
  return apiFetch(`${base(orgId)}/${recordId}/copy-notes/${noteId}`, json('PATCH', body));
}

export function deleteBibCopyNote(orgId: string, recordId: string, noteId: string): Promise<{ message: string }> {
  return apiFetch(`${base(orgId)}/${recordId}/copy-notes/${noteId}`, { method: 'DELETE' });
}

// ---------------------------------------------------------------------------
// Loan policies and circulation rules (backend: routers/library_circulation.py)
// ---------------------------------------------------------------------------

export type LoanPeriodUnit = 'hours' | 'days' | 'weeks' | 'months';
/** A loan due on a day the library is closed: due at the end of the next
 * open day, of the last open day before, or as it falls. */
export type ClosedDayDue = 'next_open_day' | 'previous_open_day' | 'keep';

export interface LibraryLoanPolicy {
  loan_policy_id: string;
  name: string;
  description: string | null;
  /** False: copies under it are for use in the library only. */
  loanable: boolean;
  loan_period: number | null;
  loan_period_unit: LoanPeriodUnit | null;
  max_renewals: number;
  /** At most this many copies under it at once, per patron; null: no limit. */
  max_loans: number | null;
  closed_day_due: ClosedDayDue;
  /** Patrons may place holds on copies lent under it. */
  holds_allowed: boolean;
  /** What loans under it are fined while overdue; null: never fined. */
  fine_policy: LibraryNamedRef | null;
  /** Rules that choose it. */
  rule_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export type LibraryLoanPolicyInput = Partial<{
  name: string;
  description: string | null;
  loanable: boolean;
  loan_period: number | null;
  loan_period_unit: LoanPeriodUnit | null;
  max_renewals: number;
  max_loans: number | null;
  closed_day_due: ClosedDayDue;
  holds_allowed: boolean;
  fine_policy_id: string | null;
}>;

export interface LibraryNamedRef {
  id: string;
  name: string;
}

export interface LibraryCirculationRule {
  rule_id: string;
  /** Each null for "any". */
  location: LibraryNamedRef | null;
  patron_category: LibraryNamedRef | null;
  loan_type: LibraryNamedRef | null;
  material_type: LibraryNamedRef | null;
  loan_policy: LibraryNamedRef;
  notes: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export type LibraryCirculationRuleInput = Partial<Record<
  'location_id' | 'patron_category_id' | 'loan_type_id' | 'material_type_id' | 'loan_policy_id' | 'notes',
  string | null
>>;

/** Which rule and policy apply to lending a copy to a patron. */
export interface LibraryCirculationMatch {
  item_id: string;
  barcode: string | null;
  title: string;
  patron_id: string | null;
  patron_name: string | null;
  location: LibraryNamedRef | null;
  patron_category: LibraryNamedRef | null;
  loan_type: LibraryNamedRef | null;
  material_type: LibraryNamedRef | null;
  rule: LibraryCirculationRule | null;
  loan_policy: LibraryLoanPolicy | null;
  loanable: boolean;
  reason: string | null;
  /** For a loan made now. */
  due_at: string | null;
  /** Every rule that matched, strongest first. */
  also_matched: LibraryCirculationRule[];
}

export function getLoanPolicies(orgId: string): Promise<{ items: LibraryLoanPolicy[] }> {
  return apiFetch(`${lib(orgId)}/loan-policies`);
}

export function createLoanPolicy(orgId: string, body: LibraryLoanPolicyInput): Promise<LibraryLoanPolicy> {
  return apiFetch(`${lib(orgId)}/loan-policies`, json('POST', body));
}

export function updateLoanPolicy(orgId: string, policyId: string, body: LibraryLoanPolicyInput): Promise<LibraryLoanPolicy> {
  return apiFetch(`${lib(orgId)}/loan-policies/${policyId}`, json('PATCH', body));
}

export function deleteLoanPolicy(orgId: string, policyId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/loan-policies/${policyId}`, { method: 'DELETE' });
}

// ---------------------------------------------------------------------------
// Fine policies (backend: routers/library_circulation.py)
// ---------------------------------------------------------------------------

export type FineUnit = 'day' | 'hour';

/** Money is sent and received as text, to the cent: "0.25". */
export interface LibraryFinePolicy {
  fine_policy_id: string;
  name: string;
  description: string | null;
  /** Fined this much for each day, or hour, overdue; null: never fined for being late. */
  overdue_fine: string | null;
  overdue_fine_unit: FineUnit;
  /** Back within this many days or hours: not fined at all. */
  grace_period: number;
  /** A loan's overdue fines come to no more than this; null: no limit. */
  max_overdue_fine: string | null;
  /** Closed days, and their hours, count too. */
  count_closed_days: boolean;
  /** A loan declared lost is charged the copy's replacement cost (if it has
   * one and this is on), else the lost-item fee (null: nothing for the
   * copy), and the processing fee. */
  charge_replacement_cost: boolean;
  lost_item_fee: string | null;
  lost_processing_fee: string | null;
  /** Refunded when the copy comes back, within the refund days (null: whenever). */
  refund_lost_fee: boolean;
  refund_processing_fee: boolean;
  lost_refund_days: number | null;
  /** A loan still out this many days after its due day is declared lost
   * automatically; null: only by staff. */
  lost_after_days: number | null;
  /** Loan policies that name it. */
  loan_policy_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export type LibraryFinePolicyInput = Partial<{
  name: string;
  description: string | null;
  overdue_fine: string | null;
  overdue_fine_unit: FineUnit;
  grace_period: number;
  max_overdue_fine: string | null;
  count_closed_days: boolean;
  charge_replacement_cost: boolean;
  lost_item_fee: string | null;
  lost_processing_fee: string | null;
  refund_lost_fee: boolean;
  refund_processing_fee: boolean;
  lost_refund_days: number | null;
  lost_after_days: number | null;
}>;

export const libraryFinePoliciesQueryKey = (orgId: string | undefined) => ['library-fine-policies', orgId];

export function getFinePolicies(orgId: string): Promise<{ items: LibraryFinePolicy[]; currency: string }> {
  return apiFetch(`${lib(orgId)}/fine-policies`);
}

export function createFinePolicy(orgId: string, body: LibraryFinePolicyInput): Promise<LibraryFinePolicy> {
  return apiFetch(`${lib(orgId)}/fine-policies`, json('POST', body));
}

export function updateFinePolicy(orgId: string, policyId: string, body: LibraryFinePolicyInput): Promise<LibraryFinePolicy> {
  return apiFetch(`${lib(orgId)}/fine-policies/${policyId}`, json('PATCH', body));
}

export function deleteFinePolicy(orgId: string, policyId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/fine-policies/${policyId}`, { method: 'DELETE' });
}

/** Strongest first: the order rules are weighed in. */
export function getCirculationRules(orgId: string): Promise<{ items: LibraryCirculationRule[] }> {
  return apiFetch(`${lib(orgId)}/circulation-rules`);
}

export function createCirculationRule(orgId: string, body: LibraryCirculationRuleInput): Promise<LibraryCirculationRule> {
  return apiFetch(`${lib(orgId)}/circulation-rules`, json('POST', body));
}

export function updateCirculationRule(
  orgId: string, ruleId: string, body: LibraryCirculationRuleInput,
): Promise<LibraryCirculationRule> {
  return apiFetch(`${lib(orgId)}/circulation-rules/${ruleId}`, json('PATCH', body));
}

export function deleteCirculationRule(orgId: string, ruleId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/circulation-rules/${ruleId}`, { method: 'DELETE' });
}

export function matchCirculationRule(
  orgId: string, params: { barcode: string; card_number?: string },
): Promise<LibraryCirculationMatch> {
  return apiFetch(`${lib(orgId)}/circulation-rules/match${buildQueryString(params)}`);
}

// ---------------------------------------------------------------------------
// Calendar (backend: routers/library_calendar.py)
// ---------------------------------------------------------------------------

export interface LibraryClosure {
  closure_id: string;
  name: string;
  starts_on: string;
  ends_on: string;
  /** On the same dates every year, from its first. */
  every_year: boolean;
  /** The dates it next covers, today's if it covers today; null once a
   * one-off closure is over. */
  next_starts_on: string | null;
  next_ends_on: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export type LibraryClosureInput = Partial<{
  name: string;
  starts_on: string;
  ends_on: string;
  every_year: boolean;
}>;

export interface LibraryCalendar {
  /** ISO weekday numbers, Monday 1 to Sunday 7. */
  closed_weekdays: number[];
  /** Coming and current first, by their next dates; then past ones, latest first. */
  closures: LibraryClosure[];
  /** Open loans, not yet overdue, due on a day the library is closed. */
  loans_due_on_closed_days: number;
  /** The library's own date and time zone. */
  today: string;
  time_zone: string;
}

export interface LibraryCalendarDay {
  date: string;
  open: boolean;
  /** The closure's name, or "Closed on Sundays". */
  closed_because: string | null;
}

export const libraryCalendarQueryKey = (orgId: string | undefined) => ['library-calendar', orgId];

export function getLibraryCalendar(orgId: string): Promise<LibraryCalendar> {
  return apiFetch(`${lib(orgId)}/calendar`);
}

export function setClosedWeekdays(orgId: string, closedWeekdays: number[]): Promise<LibraryCalendar> {
  return apiFetch(`${lib(orgId)}/calendar/weekdays`, json('PUT', { closed_weekdays: closedWeekdays }));
}

/** Each day from ``from`` to ``to``, both included (up to 366). */
export function getLibraryCalendarDays(orgId: string, from: string, to: string): Promise<{ items: LibraryCalendarDay[] }> {
  return apiFetch(`${lib(orgId)}/calendar/days${buildQueryString({ from, to })}`);
}

export function createLibraryClosure(orgId: string, body: LibraryClosureInput): Promise<LibraryClosure> {
  return apiFetch(`${lib(orgId)}/calendar/closures`, json('POST', body));
}

export function updateLibraryClosure(orgId: string, closureId: string, body: LibraryClosureInput): Promise<LibraryClosure> {
  return apiFetch(`${lib(orgId)}/calendar/closures/${closureId}`, json('PATCH', body));
}

export function deleteLibraryClosure(orgId: string, closureId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/calendar/closures/${closureId}`, { method: 'DELETE' });
}

/** Open loans due on a closed day move to the end of the next open day. */
export function moveLoansOffClosedDays(orgId: string): Promise<{ moved: number }> {
  return apiFetch(`${lib(orgId)}/calendar/move-due-dates`, { method: 'POST' });
}

// ---------------------------------------------------------------------------
// Settings (backend: routers/library_settings.py)
// ---------------------------------------------------------------------------

export interface LibrarySettings {
  /** The library's MARC organization code or ISIL, or null. */
  marc_org_code: string | null;
  /** Registered patrons may sign in to the public catalog and see their loans, holds and requests. */
  catalog_accounts_enabled: boolean;
  /** With accounts on: they may sign in with their card number and PIN, and choose their PIN there. */
  catalog_pins_enabled: boolean;
  /** With accounts on: they may renew loans there. */
  catalog_renewals_enabled: boolean;
  /** With accounts on: they may place and cancel holds there. */
  catalog_holds_enabled: boolean;
  /** With accounts on: they may request copies for the reading room there. */
  catalog_requests_enabled: boolean;
  /** What patrons are told when they request. */
  catalog_requests_note: string | null;
  /** With accounts on: patrons whose account at the library's outside sign-in service (OpenID Connect) is linked may sign in with it. */
  catalog_oidc_enabled?: boolean;
  /** The name patrons know the sign-in service by. */
  catalog_oidc_label?: string | null;
  /** The sign-in service's issuer address (https). */
  catalog_oidc_issuer?: string | null;
  catalog_oidc_client_id?: string | null;
  /** Write only: the client secret to keep (encrypted); empty removes it. Never sent back. */
  catalog_oidc_client_secret?: string | null;
  /** Whether a client secret is kept. */
  catalog_oidc_client_secret_set?: boolean;
  /** Where the sign-in service sends patrons back: to give to it. */
  catalog_oidc_redirect_uri?: string | null;
  /** Days the library is open that a copy put aside for a hold waits on the hold shelf. */
  hold_pickup_days: number;
  /** Email patrons when a copy is put aside for them. */
  notices_hold_ready: boolean;
  /** Email patrons this many days before a loan is due; null: no such notice. */
  notices_due_soon_days: number | null;
  /** Email patrons on each of these days after a loan was due (up to three). */
  notices_overdue_days: number[];
  /** Email patrons when a loan is declared lost, with what they were charged. */
  notices_lost: boolean;
  /** What every notice ends with: hours, address, telephone. */
  notices_footer: string | null;
  /** What fines and charges are in (ISO 4217). */
  currency: string;
  /** A patron who owes this much or more can't borrow, renew or place holds; null: no limit. */
  fines_limit: string | null;
  /** Days after a loan ends, or a hold closes, that it stops naming the patron: 0, within the hour; null, never. */
  anonymize_after_days?: number | null;
  /** Days the log of staff shown patrons' details keeps a day: 365 unless set; null, for good. */
  patron_reads_kept_days?: number | null;
}

/** models.library.MARC_ORG_CODE_PATTERN: a MARC organization code ("DLC",
 * "NjP") or an ISIL ("DE-101"). The server checks it too. */
export const MARC_ORG_CODE_PATTERN = /^[A-Za-z0-9][A-Za-z0-9:/-]{0,15}$/;
export const MARC_ORG_CODE_HINT =
  'A MARC organization code is letters and hyphens, such as DLC or NjP; an ISIL may also have digits, / and :, '
  + 'such as DE-101. Up to 16 characters, with no spaces.';

export const librarySettingsQueryKey = (orgId: string | undefined) => ['library-settings', orgId];

export function getLibrarySettings(orgId: string): Promise<LibrarySettings> {
  return apiFetch(`${lib(orgId)}/settings`);
}

/** Where other library systems (interlibrary loan, union catalogs,
 * cataloging clients) reach the public catalog: Library > Settings >
 * Connections. */
export interface LibraryConnections {
  /** The public catalog is on; while it is off, none of these answers. */
  catalog_public: boolean;
  /** The public catalog's page. */
  catalog_url: string;
  /** OAI-PMH, for harvesting records (marc21, oai_dc). */
  oai_pmh_url: string;
  /** SRU, for searching over HTTP with CQL. */
  sru_url: string;
  /** Z39.50, for searching: "host:port" when set, else this server's
   * address and the port; the database is the portal's name. */
  z3950: { address: string | null; port: number; database: string };
}

export const libraryConnectionsQueryKey = (orgId: string | undefined) => ['library-connections', orgId];

export function getLibraryConnections(orgId: string): Promise<LibraryConnections> {
  return apiFetch(`${lib(orgId)}/connections`);
}

/** Only the settings sent are changed. */
export function updateLibrarySettings(orgId: string, body: Partial<LibrarySettings>): Promise<LibrarySettings> {
  return apiFetch(`${lib(orgId)}/settings`, json('PUT', body));
}

// ---------------------------------------------------------------------------
// Name and subject authorities
// ---------------------------------------------------------------------------

type Page<T> = { items: T[]; total: number; limit: number; offset: number };

export function getLibraryNames(
  orgId: string,
  params?: { q?: string; name_type?: string; limit?: number; offset?: number },
): Promise<Page<LibraryName>> {
  return apiFetch(`${lib(orgId)}/names${buildQueryString(params || {})}`);
}

export function getLibraryName(orgId: string, nameId: string): Promise<LibraryName> {
  return apiFetch(`${lib(orgId)}/names/${nameId}`);
}

export function createLibraryName(orgId: string, body: LibraryNameInput): Promise<LibraryName> {
  return apiFetch(`${lib(orgId)}/names`, json('POST', body));
}

export function updateLibraryName(orgId: string, nameId: string, body: LibraryNameInput): Promise<LibraryName> {
  return apiFetch(`${lib(orgId)}/names/${nameId}`, json('PATCH', body));
}

export function deleteLibraryName(orgId: string, nameId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/names/${nameId}`, { method: 'DELETE' });
}

export function getLibrarySubjects(
  orgId: string,
  params?: { q?: string; subject_type?: string; vocabulary?: string; limit?: number; offset?: number },
): Promise<Page<LibrarySubject>> {
  return apiFetch(`${lib(orgId)}/subjects${buildQueryString(params || {})}`);
}

export function getLibrarySubject(orgId: string, subjectId: string): Promise<LibrarySubject> {
  return apiFetch(`${lib(orgId)}/subjects/${subjectId}`);
}

export function createLibrarySubject(orgId: string, body: LibrarySubjectInput): Promise<LibrarySubject> {
  return apiFetch(`${lib(orgId)}/subjects`, json('POST', body));
}

export function updateLibrarySubject(orgId: string, subjectId: string, body: LibrarySubjectInput): Promise<LibrarySubject> {
  return apiFetch(`${lib(orgId)}/subjects/${subjectId}`, json('PATCH', body));
}

export function deleteLibrarySubject(orgId: string, subjectId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/subjects/${subjectId}`, { method: 'DELETE' });
}

// ---------------------------------------------------------------------------
// Shelving locations
// ---------------------------------------------------------------------------

export function getShelvingLocations(
  orgId: string,
  params?: { include_inactive?: boolean },
): Promise<{ items: ShelvingLocation[]; total: number }> {
  return apiFetch(`${lib(orgId)}/locations${buildQueryString(params || {})}`);
}

export function createShelvingLocation(orgId: string, body: ShelvingLocationInput): Promise<ShelvingLocation> {
  return apiFetch(`${lib(orgId)}/locations`, json('POST', body));
}

export function updateShelvingLocation(
  orgId: string, locationId: string, body: ShelvingLocationInput,
): Promise<ShelvingLocation> {
  return apiFetch(`${lib(orgId)}/locations/${locationId}`, json('PATCH', body));
}

export function deleteShelvingLocation(orgId: string, locationId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/locations/${locationId}`, { method: 'DELETE' });
}

// ---------------------------------------------------------------------------
// Material types and loan types
// ---------------------------------------------------------------------------

type RawLibraryType = Omit<LibraryType, 'id'> & {
  material_type_id?: string; loan_type_id?: string; patron_category_id?: string;
};

/** The API names the id by kind (material_type_id, loan_type_id,
 * patron_category_id); here it is `id`. */
function libraryType(raw: RawLibraryType): LibraryType {
  const { material_type_id, loan_type_id, patron_category_id, ...rest } = raw;
  return { ...rest, id: (material_type_id ?? loan_type_id ?? patron_category_id)! };
}

export async function getLibraryTypes(
  orgId: string, kind: LibraryTypeKind, params?: { include_inactive?: boolean },
): Promise<{ items: LibraryType[]; total: number }> {
  const out = await apiFetch<{ items: RawLibraryType[]; total: number }>(
    `${lib(orgId)}/${kind}${buildQueryString(params || {})}`,
  );
  return { items: out.items.map(libraryType), total: out.total };
}

export async function createLibraryType(orgId: string, kind: LibraryTypeKind, body: LibraryTypeInput): Promise<LibraryType> {
  return libraryType(await apiFetch<RawLibraryType>(`${lib(orgId)}/${kind}`, json('POST', body)));
}

export async function updateLibraryType(
  orgId: string, kind: LibraryTypeKind, typeId: string, body: LibraryTypeInput,
): Promise<LibraryType> {
  return libraryType(await apiFetch<RawLibraryType>(`${lib(orgId)}/${kind}/${typeId}`, json('PATCH', body)));
}

export function deleteLibraryType(orgId: string, kind: LibraryTypeKind, typeId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/${kind}/${typeId}`, { method: 'DELETE' });
}

// ---------------------------------------------------------------------------
// Patrons
// ---------------------------------------------------------------------------

export function getLibraryPatrons(
  orgId: string,
  params?: { q?: string; category_id?: string; status?: PatronStatus | 'blocked'; limit?: number; offset?: number },
): Promise<LibraryPatronList> {
  return apiFetch(`${lib(orgId)}/patrons${buildQueryString(params || {})}`);
}

/** What loading a CSV file of patrons would do (a preview), or did. */
export interface LibraryPatronLoad {
  dry_run: boolean;
  /** Patrons' rows in the file, and what comes of them. */
  rows: number;
  create: number;
  update: number;
  unchanged: number;
  skip: number;
  /** Columns neither Madrona nor Koha names, so not read. */
  ignored_columns: string[];
  /** The first 200 problems, by the line the row starts on; any stops the load. */
  problems: { line: number; message: string }[];
  problems_total: number;
  /** The first 200 patrons registered or changed, and the columns a change changes. */
  changes: { line: number; card_number: string; action: 'create' | 'update'; name: string; fields: string[] }[];
}

/** Patrons the file matches by card number: changed by the cells filled in, or left alone. */
export type PatronLoadExisting = 'update' | 'skip';

function patronLoadForm(file: File, dryRun: boolean, existing: PatronLoadExisting) {
  const form = new FormData();
  form.append('file', file);
  form.append('dry_run', dryRun ? 'true' : 'false');
  form.append('existing', existing);
  return form;
}

export function previewPatronLoad(orgId: string, file: File, existing: PatronLoadExisting = 'update'): Promise<LibraryPatronLoad> {
  return apiFetch(`${lib(orgId)}/patrons/load`, { method: 'POST', body: patronLoadForm(file, true, existing) });
}

export function runPatronLoad(orgId: string, file: File, existing: PatronLoadExisting = 'update'): Promise<LibraryPatronLoad> {
  return apiFetch(`${lib(orgId)}/patrons/load`, { method: 'POST', body: patronLoadForm(file, false, existing) });
}

/** The patrons the list's filters find (or all), as a CSV file the loader reads back. */
export async function exportLibraryPatrons(
  orgId: string,
  params: { q?: string; category_id?: string; status?: PatronStatus | 'blocked'; for_recipient?: string },
): Promise<{ blob: Blob; filename: string }> {
  const result = await apiFetch<Blob | string>(`${lib(orgId)}/patrons/export${buildQueryString(params)}`);
  // Spreadsheets read a CSV file as UTF-8 only with a byte-order mark.
  const blob = result instanceof Blob ? result : new Blob([`\ufeff${result}`], { type: 'text/csv;charset=utf-8' });
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return { blob, filename: `patrons-${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}.csv` };
}

export function getLibraryPatron(orgId: string, patronId: string): Promise<LibraryPatron> {
  return apiFetch(`${lib(orgId)}/patrons/${patronId}`);
}

export function createLibraryPatron(orgId: string, body: LibraryPatronInput): Promise<LibraryPatron> {
  return apiFetch(`${lib(orgId)}/patrons`, json('POST', body));
}

export function updateLibraryPatron(orgId: string, patronId: string, body: LibraryPatronInput): Promise<LibraryPatron> {
  return apiFetch(`${lib(orgId)}/patrons/${patronId}`, json('PATCH', body));
}

/** Add the category's registration period to the end date, or to today if that has passed. */
export function renewLibraryPatron(orgId: string, patronId: string): Promise<LibraryPatron> {
  return apiFetch(`${lib(orgId)}/patrons/${patronId}/renew`, { method: 'POST' });
}

export function deleteLibraryPatron(orgId: string, patronId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/patrons/${patronId}`, { method: 'DELETE' });
}

/** Give the patron the PIN they chose (unlocks it, and signs them out of the public catalog). */
export function setLibraryPatronPin(orgId: string, patronId: string, pin: string): Promise<LibraryPatron> {
  return apiFetch(`${lib(orgId)}/patrons/${patronId}/pin`, json('PUT', { pin }));
}

export function removeLibraryPatronPin(orgId: string, patronId: string): Promise<LibraryPatron> {
  return apiFetch(`${lib(orgId)}/patrons/${patronId}/pin`, { method: 'DELETE' });
}

/** Let the patron try their PIN again now, after too many wrong ones. */
export function unlockLibraryPatronPin(orgId: string, patronId: string): Promise<LibraryPatron> {
  return apiFetch(`${lib(orgId)}/patrons/${patronId}/pin/unlock`, { method: 'POST' });
}

/** Their account at the library's sign-in service no longer signs them in; their catalog sessions end. */
export function unlinkLibraryPatronSignInService(orgId: string, patronId: string): Promise<LibraryPatron> {
  return apiFetch(`${lib(orgId)}/patrons/${patronId}/sign-in-service`, { method: 'DELETE' });
}

const blocks = (orgId: string, patronId: string) => `${lib(orgId)}/patrons/${patronId}/blocks`;

/** In force or to come first, then ended or lifted; newest first in each. */
export function getLibraryPatronBlocks(orgId: string, patronId: string): Promise<{ items: LibraryPatronBlock[] }> {
  return apiFetch(blocks(orgId, patronId));
}

export function createLibraryPatronBlock(
  orgId: string, patronId: string, body: LibraryPatronBlockInput,
): Promise<LibraryPatronBlock> {
  return apiFetch(blocks(orgId, patronId), json('POST', body));
}

export function updateLibraryPatronBlock(
  orgId: string, patronId: string, blockId: string, body: LibraryPatronBlockInput,
): Promise<LibraryPatronBlock> {
  return apiFetch(`${blocks(orgId, patronId)}/${blockId}`, json('PATCH', body));
}

/** End a block now, or call off one still to come; it stays as the patron's record. */
export function liftLibraryPatronBlock(
  orgId: string, patronId: string, blockId: string, reason: string | null,
): Promise<LibraryPatronBlock> {
  return apiFetch(`${blocks(orgId, patronId)}/${blockId}/lift`, json('POST', { reason }));
}

/** For a block put on by mistake. */
export function deleteLibraryPatronBlock(orgId: string, patronId: string, blockId: string): Promise<{ message: string }> {
  return apiFetch(`${blocks(orgId, patronId)}/${blockId}`, { method: 'DELETE' });
}

// ---------------------------------------------------------------------------
// Reading-room requests
// ---------------------------------------------------------------------------

export function getLibraryRequests(
  orgId: string,
  params?: {
    status?: LibraryRequestStatus | 'open' | 'closed'; patron_id?: string; item_id?: string; q?: string;
    limit?: number; offset?: number;
  },
): Promise<LibraryRequestList> {
  return apiFetch(`${lib(orgId)}/requests${buildQueryString(params || {})}`);
}

/** Reading-room statistics for a period (both days included), by the SAA/ACRL-RBMS measures. */
// ---------------------------------------------------------------------------
// Loans (backend: routers/library_loans.py)
// ---------------------------------------------------------------------------

export interface LibraryLoan {
  loan_id: string;
  /** Null once the patron (or the copy) has been deleted. */
  patron: LibraryRequestPatron | null;
  item: LibraryRequestItem | null;
  loan_policy: { id: string; name: string; max_renewals: number } | null;
  loaned_at: string;
  loaned_by: string | null;
  /** The self-check machine it was lent at, when not by staff. */
  lent_at_self_check?: string | null;
  due_at: string;
  /** The same in the library's own time: the day (YYYY-MM-DD), and the time
   * ("15:30") only for a loan counted in hours. */
  due_on: string;
  due_time: string | null;
  /** Open and past its due date. */
  overdue: boolean;
  renewals: number;
  last_renewed_at: string | null;
  returned_at: string | null;
  returned_by: string | null;
  /** The self-check machine it was checked in at, when not by staff. */
  returned_at_self_check?: string | null;
  /** Declared lost: the loan ended then (``returned_at`` with it). */
  lost_at?: string | null;
  /** Declared lost by the schedule, its fine policy's days after it was due. */
  lost_automatically?: boolean;
  /** No longer naming the patron (the library's privacy setting). */
  anonymized?: boolean;
  /** Open loans whose fine policy says so: the day (YYYY-MM-DD) it will be
   * declared lost automatically. */
  lost_on?: string | null;
  /** A copy declared lost, checked in after. */
  found_at?: string | null;
  found_by?: string | null;
  /** Open loans: what declaring it lost would charge, if anything. */
  lost_fees?: LibraryLostFees | null;
  /** Checking in only: the copy was put aside for this hold; it goes to the
   * hold shelf, not back on the shelf. */
  put_aside_for?: LibraryHold | null;
  /** Checking out only: the patron's hold had another copy put aside; where
   * that copy goes now. */
  other_copy_now?: LibraryHoldShelving | null;
  /** Open and overdue under a policy that fines: what it would be fined if it came back now. */
  fine_so_far?: LibraryLoanFine | null;
  /** Checking in, renewing or declaring lost only: the overdue fine just charged. */
  charged?: LibraryLoanFine | null;
  /** Declaring lost only: what was charged for the copy and processing. */
  charged_lost?: LibraryLostCharge[];
  /** Checking in a copy declared lost only: what was refunded. */
  found?: LibraryLoanFound | null;
}

export interface LibraryLostFees {
  /** For the copy: its replacement cost (``from_copy``), or the policy's lost-item fee. */
  for_copy: string | null;
  from_copy: boolean;
  processing: string | null;
  /** Refunded if it comes back, within ``refund_days`` of being declared lost (null: whenever). */
  refunds_copy: boolean;
  refunds_processing: boolean;
  refund_days: number | null;
  currency: string;
}

export interface LibraryLostCharge {
  charge_id: string;
  kind: LibraryChargeKind;
  kind_label: string;
  amount: string;
  currency: string;
}

export interface LibraryLoanFound {
  /** Back in time for the policy to refund (else every charge stands). */
  in_time: boolean;
  /** Was still owed on the refunded charges, and no longer is. */
  no_longer_owed: string;
  /** Was paid on them, and is owed back to the patron. */
  refund_due: string;
  /** Charges for the copy that stand. */
  kept: LibraryLostCharge[];
  currency: string;
}

export interface LibraryLoanFine {
  amount: string;
  units: number;
  unit: FineUnit;
  currency: string;
  charge_id: string | null;
}

export type LoanStatusFilter = 'open' | 'overdue' | 'returned' | 'lost' | 'all';

export function getLibraryLoans(
  orgId: string,
  params?: { status?: LoanStatusFilter; patron_id?: string; item_id?: string; q?: string; limit?: number; offset?: number },
): Promise<{ items: LibraryLoan[]; total: number; limit: number; offset: number }> {
  return apiFetch(`${lib(orgId)}/loans${buildQueryString(params || {})}`);
}

/** A patron at the loan desk: what staff need to know before lending. */
export interface LibraryDeskPatron extends LibraryRequestPatron {
  category_name: string | null;
  /** Why they can't borrow anything today, if they can't. */
  cannot_borrow: string | null;
  on_loan: number;
  overdue: number;
  /** What they owe the library. */
  owed: string;
  currency: string;
  /** On the hold shelf for them, and still to come. */
  holds_ready: LibraryHold[];
  holds_waiting: number;
}

/** Refreshed with the loans: every loans query starts with the first two. */
export const libraryDeskPatronKey = (orgId: string, patronId: string) => ['library-loans', orgId, 'desk-patron', patronId];

/** Whose card this is. Not found (404), no patron has it. */
export function findLibraryPatronByCard(orgId: string, cardNumber: string): Promise<LibraryDeskPatron> {
  return apiFetch(`${lib(orgId)}/loans/patron`, json('POST', { card_number: cardNumber }));
}

export function getLibraryDeskPatron(orgId: string, patronId: string): Promise<LibraryDeskPatron> {
  return apiFetch(`${lib(orgId)}/loans/patron/${patronId}`);
}

/** Lend a copy: the patron by id or card number, the copy by id or barcode. */
export function checkOutLibraryLoan(
  orgId: string,
  body: ({ patron_id: string } | { card_number: string }) & ({ item_id: string } | { barcode: string }),
): Promise<LibraryLoan> {
  return apiFetch(`${lib(orgId)}/loans`, json('POST', body));
}

/** Check in the copy scanned. */
export function checkInLibraryCopy(orgId: string, body: { barcode: string } | { item_id: string }): Promise<LibraryLoan> {
  return apiFetch(`${lib(orgId)}/loans/check-in`, json('POST', body));
}

export function checkInLibraryLoan(orgId: string, loanId: string): Promise<LibraryLoan> {
  return apiFetch(`${lib(orgId)}/loans/${loanId}/check-in`, { method: 'POST' });
}

export function renewLibraryLoan(orgId: string, loanId: string): Promise<LibraryLoan> {
  return apiFetch(`${lib(orgId)}/loans/${loanId}/renew`, { method: 'POST' });
}

/** The copy isn't coming back: end the loan and charge as the fine policy says. */
export function declareLibraryLoanLost(orgId: string, loanId: string): Promise<LibraryLoan> {
  return apiFetch(`${lib(orgId)}/loans/${loanId}/lost`, { method: 'POST' });
}

// ---------------------------------------------------------------------------
// Holds (backend: routers/library_holds.py)
// ---------------------------------------------------------------------------

/** In the queue (waiting), a copy on the hold shelf for the patron (ready),
 * then borrowed (fulfilled), cancelled, or not collected or no longer needed
 * in time (expired). */
export type LibraryHoldStatus = 'waiting' | 'ready' | 'fulfilled' | 'cancelled' | 'expired';
export type HoldStatusFilter = 'open' | 'waiting' | 'ready' | 'closed' | 'all';

export interface LibraryHold {
  hold_id: string;
  status: LibraryHoldStatus;
  /** Null once the patron (or the record) has been deleted, or the closed hold no longer names them. */
  patron: LibraryRequestPatron | null;
  /** No longer naming the patron (the library's privacy setting). */
  anonymized?: boolean;
  record: { bib_record_id: string; title: string; statement_of_responsibility: string | null } | null;
  /** The copy asked for, for a hold on one copy, or the copy put aside. */
  item: LibraryRequestItem | null;
  item_level: boolean;
  /** Waiting: its place in the title's queue, first 1. */
  queue_position: number | null;
  /** Waiting, and passed over today: suspended, or past the day it was needed by. */
  suspended: boolean;
  lapsed: boolean;
  suspended_until: string | null;
  expires_on: string | null;
  notes: string | null;
  cancel_reason: string | null;
  placed_online: boolean;
  placed_at: string;
  placed_by: string | null;
  ready_at: string | null;
  /** The last day to collect the copy put aside, and whether it has passed. */
  pickup_by: string | null;
  past_pickup: boolean;
  loan_id: string | null;
  closed_at: string | null;
  closed_by: string | null;
}

/** Where a copy goes now: put aside for ``hold``, or (null) back on the shelf. */
export interface LibraryHoldShelving {
  item: LibraryRequestItem;
  hold: LibraryHold | null;
}

export type LibraryHoldPlacement = (
  ({ patron_id: string } | { card_number: string })
  & ({ bib_record_id: string } | { item_id: string; item_level?: boolean } | { barcode: string; item_level?: boolean })
  & { suspended_until?: string | null; expires_on?: string | null; notes?: string | null }
);

export function getLibraryHolds(
  orgId: string,
  params?: {
    status?: HoldStatusFilter; patron_id?: string; bib_record_id?: string; q?: string; limit?: number; offset?: number;
  },
): Promise<{ items: LibraryHold[]; total: number; limit: number; offset: number }> {
  return apiFetch(`${lib(orgId)}/holds${buildQueryString(params || {})}`);
}

/** A hold on a title (its record, or any copy of it), or with ``item_level`` on one copy only. */
export function placeLibraryHold(orgId: string, body: LibraryHoldPlacement): Promise<LibraryHold> {
  return apiFetch(`${lib(orgId)}/holds`, json('POST', body));
}

/** Only the fields sent change; null clears a date. */
export function updateLibraryHold(
  orgId: string, holdId: string,
  body: Partial<{ suspended_until: string | null; expires_on: string | null; notes: string | null }>,
): Promise<LibraryHold> {
  return apiFetch(`${lib(orgId)}/holds/${holdId}`, json('PATCH', body));
}

export function cancelLibraryHold(
  orgId: string, holdId: string, reason?: string | null,
): Promise<{ hold: LibraryHold; copy_now: LibraryHoldShelving | null }> {
  return apiFetch(`${lib(orgId)}/holds/${holdId}/cancel`, json('POST', { reason: reason ?? null }));
}

/** Copies on the shelf that holds wait for, each with the hold it would go to, in shelf order. */
export function getLibraryHoldsToPull(orgId: string): Promise<{ items: { item: LibraryRequestItem; hold: LibraryHold }[] }> {
  return apiFetch(`${lib(orgId)}/holds/to-pull`);
}

/** A copy pulled from the shelf: put aside for the first hold it can fill. */
export function putAsideLibraryCopy(orgId: string, body: { barcode: string } | { item_id: string }): Promise<LibraryHold> {
  return apiFetch(`${lib(orgId)}/holds/put-aside`, json('POST', body));
}

/** Expire holds not collected by their day, and waiting ones no longer needed. */
export function clearLibraryHoldShelf(
  orgId: string,
): Promise<{ expired: number; copies: LibraryHoldShelving[]; lapsed: number }> {
  return apiFetch(`${lib(orgId)}/holds/clear-shelf`, { method: 'POST' });
}

// ---------------------------------------------------------------------------
// Notices to patrons (backend: routers/library_notices.py)
// ---------------------------------------------------------------------------

export type LibraryNoticeKind = 'hold_ready' | 'due_soon' | 'overdue' | 'lost';
/** Waiting to be sent, sent, not sent (tried again up to three times), or for
 * a patron with no email address, to tell another way. */
export type LibraryNoticeStatus = 'queued' | 'sent' | 'failed' | 'no_address';

export interface LibraryNotice {
  notice_id: string;
  /** Null once the patron has been deleted, or the loan or hold it was about no longer names them. */
  patron: LibraryRequestPatron | null;
  /** About a loan or hold that no longer names the patron. */
  anonymized?: boolean;
  kind: LibraryNoticeKind;
  kind_label: string;
  /** Overdue: which of the library's notices, 1 to 3; otherwise 0. */
  stage: number;
  /** What it was about, as it was when made. */
  title: string | null;
  item_label: string | null;
  /** The due day, or the last day to collect. */
  about_on: string;
  status: LibraryNoticeStatus;
  status_label: string;
  attempts: number;
  last_error: string | null;
  created_at: string;
  sent_at: string | null;
  /** A letter printed for a notice that couldn't be emailed. */
  printed_at?: string | null;
  loan_id: string | null;
  hold_id: string | null;
}

export interface LibraryNoticeList {
  items: LibraryNotice[];
  total: number;
  limit: number;
  offset: number;
  /** The server sends email at all. */
  email_enabled: boolean;
  /** The library has any notice turned on. */
  notices_on: boolean;
}

export const libraryNoticesQueryKey = (orgId: string | undefined) => ['library-notices', orgId];

export function getLibraryNotices(
  orgId: string,
  params?: {
    patron_id?: string;
    status?: LibraryNoticeStatus | 'all';
    kind?: LibraryNoticeKind | 'all';
    limit?: number;
    offset?: number;
  },
): Promise<LibraryNoticeList> {
  return apiFetch(`${lib(orgId)}/notices${buildQueryString(params || {})}`);
}

/** Make and send the notices due now, whatever the hour; and any to try again. */
export function sendLibraryNotices(orgId: string): Promise<{
  sent: number; failed: number; no_address: number; more: boolean; skipped: 'email_off' | 'off' | 'busy' | null;
}> {
  return apiFetch(`${lib(orgId)}/notices/send`, { method: 'POST' });
}

// ---------------------------------------------------------------------------
// The words of the library's notices (backend: routers/library_notice_texts.py)
// ---------------------------------------------------------------------------

export interface LibraryNoticeWords {
  subject: string;
  opening: string;
  closing: string;
}

export interface LibraryNoticeText extends LibraryNoticeWords {
  kind: LibraryNoticeKind;
  /** 1 to 3 for an overdue notice's stage; 0 otherwise. */
  stage: number;
  label: string;
  /** Madrona's own words for it. */
  standard: LibraryNoticeWords;
  /** Whether any of its words are the library's own. */
  own: boolean;
}

/** Words to save or preview. null: Madrona's own; an empty opening or closing: nothing there. */
export type LibraryNoticeWordsInput = { [K in keyof LibraryNoticeWords]: string | null };

export const libraryNoticeTextsQueryKey = (orgId: string) => ['library-notice-texts', orgId] as const;

export function getLibraryNoticeTexts(
  orgId: string,
): Promise<{ items: LibraryNoticeText[]; placeholders: Record<string, string> }> {
  return apiFetch(`${lib(orgId)}/notice-texts`);
}

export function saveLibraryNoticeText(
  orgId: string, kind: LibraryNoticeKind, stage: number, body: LibraryNoticeWordsInput,
): Promise<LibraryNoticeText> {
  return apiFetch(`${lib(orgId)}/notice-texts/${kind}/${stage}`, json('PUT', body));
}

/** The notice as these words would make it, about made-up copies: nothing is saved or sent. */
export function previewLibraryNoticeText(
  orgId: string, kind: LibraryNoticeKind, stage: number, body: LibraryNoticeWordsInput,
): Promise<{ subject: string; text: string; html: string }> {
  return apiFetch(`${lib(orgId)}/notice-texts/${kind}/${stage}/preview`, json('POST', body));
}

// ---------------------------------------------------------------------------
// Fines and charges (backend: routers/library_fines.py)
// ---------------------------------------------------------------------------

export type LibraryChargeKind = 'overdue' | 'lost' | 'lost_processing' | 'manual';
export type LibraryChargeActionKind = 'payment' | 'waiver' | 'cancellation' | 'found' | 'refund';
export type LibraryPaymentMethod = 'cash' | 'card' | 'cheque' | 'other';
/** How a payment or refund was made: money, or a set-off, what was owed back paying what is owed. */
export type LibraryActionMethod = LibraryPaymentMethod | 'set_off';

export const PAYMENT_METHODS: { value: LibraryPaymentMethod; label: string }[] = [
  { value: 'cash', label: 'Cash' },
  { value: 'card', label: 'Card' },
  { value: 'cheque', label: 'Cheque' },
  { value: 'other', label: 'Other' },
];

export interface LibraryChargeAction {
  action_id: string;
  kind: LibraryChargeActionKind;
  kind_label: string;
  amount: string;
  method: LibraryActionMethod | null;
  method_label: string | null;
  /** A receipt or transaction number. */
  reference: string | null;
  /** Why it was waived or cancelled; a payment's or refund's note. */
  note: string | null;
  /** One payment or waiver over several charges shares this. */
  batch_id: string;
  created_at: string;
  created_by: string | null;
}

export interface LibraryCharge {
  charge_id: string;
  kind: LibraryChargeKind;
  kind_label: string;
  /** Staff's words, or "5 days overdue". */
  description: string | null;
  /** Null once the patron has been deleted. */
  patron: LibraryRequestPatron | null;
  loan_id: string | null;
  item_id: string | null;
  /** The copy's barcode now, while it exists. */
  barcode: string | null;
  bib_record_id: string | null;
  /** As they were when charged. */
  title: string | null;
  item_label: string | null;
  amount: string;
  outstanding: string;
  paid: string;
  waived: string;
  cancelled: string;
  /** A lost copy that came back: owed and no longer; paid and owed back; given back. */
  found?: string;
  refund_due?: string;
  refunded?: string;
  status: 'owed' | 'settled';
  due_at: string | null;
  overdue_until: string | null;
  overdue_units: number | null;
  overdue_unit: FineUnit | null;
  created_at: string;
  created_by: string | null;
  actions: LibraryChargeAction[];
}

export interface LibraryChargeList {
  items: LibraryCharge[];
  total: number;
  limit: number;
  offset: number;
  currency: string;
  /** Still owed on every charge the filters find, and owed back on them. */
  outstanding_total: string;
  refund_due_total?: string;
  /** Listing one patron's charges: what they owe, and what the library owes them back. */
  balance?: string | null;
  fines_limit: string | null;
  refund_due?: string | null;
}

/** A payment, waiver or refund over one or more charges; or a set-off, a refund and a payment of ``amount`` each. */
export interface LibraryChargeBatch {
  batch_id: string;
  kind: LibraryChargeActionKind | 'set_off';
  amount: string;
  currency: string;
  charges: LibraryCharge[];
  /** What the patron owes now, and what the library owes them back. */
  balance: string;
  refund_due?: string;
}

export interface LibraryTransaction extends LibraryChargeAction {
  charge_id: string;
  charge_kind: LibraryChargeKind;
  charge_label: string;
  charge_description: string | null;
  title: string | null;
  patron: LibraryRequestPatron | null;
}

export interface LibraryTransactionList {
  items: LibraryTransaction[];
  total: number;
  limit: number;
  offset: number;
  currency: string;
  start: string;
  end: string;
  totals: {
    payments: string;
    waivers: string;
    cancellations: string;
    /** Owed on lost copies that came back, and no longer. */
    found?: string;
    /** Money given back. */
    refunds?: string;
    /** Owed back and put towards what was owed: no money changed hands, so neither paid nor given back. */
    set_off?: string;
    /** Payments, and refunds, by method. */
    by_method: Record<LibraryPaymentMethod, string>;
    refunds_by_method?: Record<LibraryPaymentMethod, string>;
    /** Charged in the period. */
    charged: string;
  };
}

export const libraryChargesQueryKey = (orgId: string | undefined) => ['library-charges', orgId];

export function getLibraryCharges(
  orgId: string,
  params?: {
    status?: 'owed' | 'settled' | 'refund_due' | 'all';
    kind?: LibraryChargeKind;
    patron_id?: string;
    q?: string;
    limit?: number;
    offset?: number;
  },
): Promise<LibraryChargeList> {
  return apiFetch(`${lib(orgId)}/fines/charges${buildQueryString(params || {})}`);
}

/** Charge a patron for something other than an overdue fine. */
export function addLibraryCharge(
  orgId: string,
  body: ({ patron_id: string } | { card_number: string }) & {
    amount: string; description: string; item_id?: string; barcode?: string;
  },
): Promise<LibraryCharge> {
  return apiFetch(`${lib(orgId)}/fines/charges`, json('POST', body));
}

/** A payment towards a patron's charges (those chosen, or all), oldest first. */
export function payLibraryCharges(
  orgId: string,
  body: {
    patron_id: string; charge_ids?: string[]; amount: string; method: LibraryPaymentMethod;
    reference?: string | null; note?: string | null;
  },
): Promise<LibraryChargeBatch> {
  return apiFetch(`${lib(orgId)}/fines/pay`, json('POST', body));
}

/** Waive some (``amount``) or all of a patron's charges, oldest first. */
export function waiveLibraryCharges(
  orgId: string,
  body: { patron_id: string; charge_ids?: string[]; amount?: string | null; reason: string },
): Promise<LibraryChargeBatch> {
  return apiFetch(`${lib(orgId)}/fines/waive`, json('POST', body));
}

/** Give back some (``amount``) or all of what is owed back to a patron, oldest first. */
export function refundLibraryCharges(
  orgId: string,
  body: {
    patron_id: string; charge_ids?: string[]; amount?: string | null; method: LibraryPaymentMethod;
    reference?: string | null; note?: string | null;
  },
): Promise<LibraryChargeBatch> {
  return apiFetch(`${lib(orgId)}/fines/refund`, json('POST', body));
}

/** Put some (``amount``) or as much as can be of what is owed back to a patron towards what they owe
 * (the charges chosen, or all), oldest first. No money changes hands. */
export function setOffLibraryCharges(
  orgId: string,
  body: { patron_id: string; charge_ids?: string[]; amount?: string | null; note?: string | null },
): Promise<LibraryChargeBatch> {
  return apiFetch(`${lib(orgId)}/fines/set-off`, json('POST', body));
}

/** Cancel what is still owed on a charge made in error. */
export function cancelLibraryCharge(orgId: string, chargeId: string, reason: string): Promise<LibraryCharge> {
  return apiFetch(`${lib(orgId)}/fines/charges/${chargeId}/cancel`, json('POST', { reason }));
}

/** Payments, waivers, cancellations and refunds between two days (the library's), newest first. */
export function getLibraryTransactions(
  orgId: string,
  params?: {
    start?: string; end?: string; kind?: LibraryChargeActionKind; method?: LibraryActionMethod;
    limit?: number; offset?: number;
  },
): Promise<LibraryTransactionList> {
  return apiFetch(`${lib(orgId)}/fines/transactions${buildQueryString(params || {})}`);
}

// ---------------------------------------------------------------------------
// The reading-room sign-in register
// ---------------------------------------------------------------------------

/** Newest first. ``day`` is in the library's time zone. */
export function getLibraryVisits(
  orgId: string,
  params?: { day?: string; signed_in?: boolean; patron_id?: string; limit?: number; offset?: number },
): Promise<LibraryVisitList> {
  return apiFetch(`${lib(orgId)}/visits${buildQueryString(params || {})}`);
}

export function signInLibraryVisit(
  orgId: string, body: { card_number: string } | { patron_id: string },
): Promise<LibraryVisit> {
  return apiFetch(`${lib(orgId)}/visits`, json('POST', body));
}

/** Now, or ``at`` (an ISO time with its offset) for a reader who left earlier. */
export function signOutLibraryVisit(orgId: string, visitId: string, at?: string | null): Promise<LibraryVisit> {
  return apiFetch(`${lib(orgId)}/visits/${visitId}/sign-out`, json('POST', { at: at ?? null }));
}

export function signOutAllLibraryVisits(orgId: string): Promise<{ signed_out: number }> {
  return apiFetch(`${lib(orgId)}/visits/sign-out-all`, { method: 'POST' });
}

/** A sign-in made by mistake. */
export function deleteLibraryVisit(orgId: string, visitId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/visits/${visitId}`, { method: 'DELETE' });
}

export function getReadingRoomStatistics(orgId: string, start: string, end: string): Promise<ReadingRoomStatistics> {
  return apiFetch(`${lib(orgId)}/requests/statistics${buildQueryString({ start, end })}`);
}

/** Loans, renewals, the two together, and the patrons who borrowed or renewed, each once. */
export interface CirculationCounts {
  loans: number;
  renewals: number;
  circulation: number;
  active_borrowers: number;
}

/** A month (YYYY-MM), a type, category or location, a deleted copy or patron, or none. */
export interface CirculationGroup extends CirculationCounts {
  label: string;
  id?: string | null;
  month?: string | null;
  record_type?: string | null;
  associated?: boolean | null;
  copy_deleted?: boolean | null;
}

/** Where: the desk, each self-check machine by name, the catalog. */
export interface CirculationChannel extends CirculationCounts {
  via: 'desk' | 'self_check' | 'catalog';
  machine_id: string | null;
  label: string;
  returns: number;
}

export interface CirculationStatistics {
  start: string;
  end: string;
  /** Days are counted midnight to midnight in this time zone. */
  timezone: string;
  totals: CirculationCounts & {
    returns: number;
    returned_late: number;
    declared_lost: number;
    declared_lost_automatically: number;
    found: number;
    holds_placed: number;
    holds_filled: number;
    holds_cancelled: number;
    holds_expired: number;
    new_registrations: number;
  };
  by_month: CirculationGroup[];
  by_record_type: CirculationGroup[];
  by_material_type: CirculationGroup[];
  by_loan_type: CirculationGroup[];
  by_category: CirculationGroup[];
  by_location: CirculationGroup[];
  by_channel: CirculationChannel[];
  most_borrowed: { bib_record_id: string; title: string; label: string; loans: number; renewals: number; active_borrowers: number }[];
}

export function getCirculationStatistics(orgId: string, start: string, end: string): Promise<CirculationStatistics> {
  return apiFetch(`${lib(orgId)}/loans/statistics${buildQueryString({ start, end })}`);
}

/** The same figures as a CSV file, a row each: section, group, measure, value. */
export async function downloadCirculationStatistics(
  orgId: string, start: string, end: string,
): Promise<{ blob: Blob; filename: string }> {
  const result = await apiFetch<Blob | string>(`${lib(orgId)}/loans/statistics${buildQueryString({ start, end, format: 'csv' })}`);
  // Spreadsheets read a CSV file as UTF-8 only with a byte-order mark.
  const blob = result instanceof Blob ? result : new Blob([`\ufeff${result}`], { type: 'text/csv;charset=utf-8' });
  return { blob, filename: `circulation-${start}-to-${end}.csv` };
}

// ---------------------------------------------------------------------------
// Ready-made reports (backend: routers/library_reports.py, services/library_reports.py)
// ---------------------------------------------------------------------------

export type LibraryReportParam = 'period' | 'location' | 'min_days' | 'kinds';
export type LibraryReportFormat = 'csv' | 'excel' | 'pdf' | 'html';
export type LibraryReportKind = 'missing' | 'lost' | 'damaged' | 'withdrawn';

export interface LibraryReportDefinition {
  key: string;
  title: string;
  description: string;
  /** The permission running it takes. */
  permission: string;
  params: LibraryReportParam[];
}

export interface LibraryReport {
  key: string;
  title: string;
  /** What the table is: the period, the location, "now". */
  subtitle: string;
  columns: { field: string; label: string }[];
  /** The first 500; ``total`` says how many there are. */
  rows: Record<string, string | number | null>[];
  total: number;
  note: string | null;
  /** Every column the report has, shown or not, in its own order. */
  all_columns?: { field: string; label: string }[];
}

export type LibraryReportFilterOp = 'contains' | 'is' | 'at_least' | 'at_most';

/** Which columns, in what order, sorted how, which rows (services/library_report_views.py). */
export interface LibraryReportView {
  /** Empty: every column, in the report's order. */
  columns: string[];
  sort: string | null;
  descending: boolean;
  filters: { field: string; op: LibraryReportFilterOp; value: string }[];
}

/** A period worked out on the library's day each time; 'dates': chosen dates. */
export type LibraryReportPeriod =
  | 'this_month' | 'last_month' | 'this_year' | 'last_year' | 'last_30_days' | 'last_12_months' | 'dates';

export interface LibraryReportParams {
  start?: string;
  end?: string;
  /** A moving period, instead of start and end. */
  period?: Exclude<LibraryReportPeriod, 'dates'>;
  location_id?: string;
  min_days?: number;
  kinds?: LibraryReportKind[];
  view?: LibraryReportView;
}

/** The query string for a report: the view goes as JSON. */
function reportQuery(params: LibraryReportParams, extra: Record<string, string> = {}): string {
  const { view, ...rest } = params;
  const hasView = view && (view.columns.length || view.sort || view.filters.length);
  return buildQueryString({ ...rest, ...(hasView ? { view: JSON.stringify(view) } : {}), ...extra });
}

export function getLibraryReports(orgId: string): Promise<{ items: LibraryReportDefinition[] }> {
  return apiFetch(`${lib(orgId)}/reports`);
}

export function getLibraryReport(orgId: string, key: string, params: LibraryReportParams): Promise<LibraryReport> {
  return apiFetch(`${lib(orgId)}/reports/${key}${reportQuery(params)}`);
}

const REPORT_TYPES: Record<LibraryReportFormat, [string, string]> = {
  csv: ['csv', 'text/csv;charset=utf-8'],
  excel: ['xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'],
  pdf: ['pdf', 'application/pdf'],
  html: ['html', 'text/html;charset=utf-8'],
};

/** A report as a file: every row. */
export async function downloadLibraryReport(
  orgId: string, key: string, format: LibraryReportFormat, params: LibraryReportParams,
): Promise<{ blob: Blob; filename: string }> {
  const result = await apiFetch<Blob | string>(`${lib(orgId)}/reports/${key}${reportQuery(params, { format })}`);
  const [ext, type] = REPORT_TYPES[format];
  const blob = result instanceof Blob ? result : new Blob([format === 'csv' ? `\ufeff${result}` : result], { type });
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return { blob, filename: `${key}-${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}.${ext}` };
}

// ---------------------------------------------------------------------------
// Saved reports (backend: routers/library_reports.py)
// ---------------------------------------------------------------------------

export interface LibrarySavedReport {
  saved_report_id: string;
  name: string;
  report_key: string;
  report_title: string;
  period: LibraryReportPeriod | null;
  period_label: string | null;
  start: string | null;
  end: string | null;
  location_id: string | null;
  location: string | null;
  min_days: number | null;
  kinds: LibraryReportKind[];
  view: LibraryReportView;
  created_at: string | null;
  created_by: string | null;
  updated_at: string | null;
  updated_by: string | null;
}

export interface LibrarySavedReportInput {
  name?: string;
  report_key?: string;
  period?: LibraryReportPeriod | null;
  start?: string | null;
  end?: string | null;
  location_id?: string | null;
  min_days?: number | null;
  kinds?: LibraryReportKind[];
  view?: LibraryReportView;
}

export const librarySavedReportsQueryKey = (orgId: string) => ['library-saved-reports', orgId] as const;

export function getLibrarySavedReports(orgId: string): Promise<{ items: LibrarySavedReport[] }> {
  return apiFetch(`${lib(orgId)}/saved-reports`);
}

export function createLibrarySavedReport(orgId: string, body: LibrarySavedReportInput): Promise<LibrarySavedReport> {
  return apiFetch(`${lib(orgId)}/saved-reports`, json('POST', body));
}

export function updateLibrarySavedReport(
  orgId: string, savedId: string, body: LibrarySavedReportInput,
): Promise<LibrarySavedReport> {
  return apiFetch(`${lib(orgId)}/saved-reports/${savedId}`, json('PATCH', body));
}

export function deleteLibrarySavedReport(orgId: string, savedId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/saved-reports/${savedId}`, { method: 'DELETE' });
}

/** Requests waiting to be fetched, in shelf order. */
export function getLibraryPagingList(
  orgId: string,
  params?: { location_id?: string; through?: string },
): Promise<LibraryPagingList> {
  return apiFetch(`${lib(orgId)}/requests/paging${buildQueryString(params || {})}`);
}

export function getLibraryRequest(orgId: string, requestId: string): Promise<LibraryRequest> {
  return apiFetch(`${lib(orgId)}/requests/${requestId}`);
}

export function createLibraryRequest(orgId: string, body: LibraryRequestInput): Promise<LibraryRequest> {
  return apiFetch(`${lib(orgId)}/requests`, json('POST', body));
}

export function updateLibraryRequest(
  orgId: string, requestId: string, body: { needed_on?: string | null; notes?: string | null },
): Promise<LibraryRequest> {
  return apiFetch(`${lib(orgId)}/requests/${requestId}`, json('PATCH', body));
}

/** The copy is at the desk, handed out, taken back, or back on the shelf. */
export function stepLibraryRequest(orgId: string, requestId: string, step: LibraryRequestStep): Promise<LibraryRequest> {
  return apiFetch(`${lib(orgId)}/requests/${requestId}/${step}`, { method: 'POST' });
}

/** ``not_on_shelf``: staff went to fetch the copy and it was not there; it is marked missing. */
export function cancelLibraryRequest(
  orgId: string, requestId: string, body: { reason?: string | null; not_on_shelf?: boolean } = {},
): Promise<LibraryRequest> {
  return apiFetch(`${lib(orgId)}/requests/${requestId}/cancel`, json('POST', body));
}

// ---------------------------------------------------------------------------
// Media, on a record or on one item (copy)
// ---------------------------------------------------------------------------

/** Where a media route acts: a record, or one item under a holding. */
export type BibMediaTarget =
  | { kind: 'record'; recordId: string }
  | { kind: 'item'; recordId: string; holdingId: string; itemId: string };

const mediaBase = (orgId: string, t: BibMediaTarget) =>
  t.kind === 'record'
    ? `${base(orgId)}/${t.recordId}/media`
    : `${base(orgId)}/${t.recordId}/holdings/${t.holdingId}/items/${t.itemId}/media`;

export function listBibMedia(orgId: string, target: BibMediaTarget): Promise<{ media: BibMedia[]; count: number }> {
  return apiFetch(mediaBase(orgId, target));
}

export function linkBibMedia(orgId: string, target: BibMediaTarget, body: BibMediaLinkInput): Promise<unknown> {
  return apiFetch(mediaBase(orgId, target), json('POST', body));
}

export function updateBibMedia(
  orgId: string, target: BibMediaTarget, mediaId: string,
  body: { caption_override?: string | null; usage_type?: string | null; sort_order?: number },
): Promise<BibMedia> {
  return apiFetch(`${mediaBase(orgId, target)}/${mediaId}`, json('PATCH', body));
}

export function unlinkBibMedia(orgId: string, target: BibMediaTarget, mediaId: string): Promise<{ message: string }> {
  return apiFetch(`${mediaBase(orgId, target)}/${mediaId}`, { method: 'DELETE' });
}

export function setPrimaryBibMedia(orgId: string, target: BibMediaTarget, mediaId: string): Promise<unknown> {
  return apiFetch(`${mediaBase(orgId, target)}/${mediaId}/primary`, { method: 'PUT' });
}

// ---------------------------------------------------------------------------
// MARC import and export
// ---------------------------------------------------------------------------

export interface MarcPreviewRecord {
  index: number;
  title: string;
  record_type: RecordType;
  statement_of_responsibility: string | null;
  date_display: string | null;
  isbn: string | null;
  names: number;
  subjects: number;
  holdings: number;
  items: number;
  /** Why it looks like a record the library already has, or null. */
  duplicate: string | null;
  warnings: string[];
}

export interface MarcPreview {
  dry_run: true;
  total: number;
  new: number;
  duplicates: number;
  by_type: Record<string, number>;
  records: MarcPreviewRecord[];
  errors: string[];
  /** About the file as a whole, not one record. */
  warnings?: string[];
  unknown_locations: string[];
}

export interface MarcImportResult {
  dry_run: false;
  created: number;
  skipped_duplicates: number;
  names_added: number;
  names_matched: number;
  subjects_added: number;
  subjects_matched: number;
  holdings: number;
  items: number;
  items_skipped: number;
  copy_notes?: number;
  warnings: string[];
  errors: string[];
}

export type MarcDuplicates = 'skip' | 'create';

function marcForm(file: File, dryRun: boolean, duplicates: MarcDuplicates) {
  const form = new FormData();
  form.append('file', file);
  form.append('dry_run', dryRun ? 'true' : 'false');
  form.append('duplicates', duplicates);
  return form;
}

export function previewMarcImport(orgId: string, file: File, duplicates: MarcDuplicates = 'skip'): Promise<MarcPreview> {
  return apiFetch(`${lib(orgId)}/import`, { method: 'POST', body: marcForm(file, true, duplicates) });
}

export function runMarcImport(orgId: string, file: File, duplicates: MarcDuplicates = 'skip'): Promise<MarcImportResult> {
  return apiFetch(`${lib(orgId)}/import`, { method: 'POST', body: marcForm(file, false, duplicates) });
}

export type MarcFormat = 'marcxml' | 'marc';

/** Export the records a search finds (or all of them) as a MARC file. */
export async function exportMarc(
  orgId: string,
  params: { format: MarcFormat } & LibraryRecordFilters,
): Promise<{ blob: Blob; filename: string }> {
  const result = await apiFetch<Blob | string>(`${lib(orgId)}/export${buildQueryString(params)}`);
  const type = params.format === 'marc' ? 'application/marc' : 'application/marcxml+xml';
  const blob = result instanceof Blob ? result : new Blob([result], { type });
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  const stamp = `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}`;
  return { blob, filename: `library-records-${stamp}.${params.format === 'marc' ? 'mrc' : 'xml'}` };
}

// ---------------------------------------------------------------------------
// Copy cataloging: find a record by ISBN or LCCN in another catalog and copy it
// ---------------------------------------------------------------------------

export interface CopyCatalogSource {
  key: string;
  label: string;
  note: string | null;
}

export interface CopyCatalogExisting {
  bib_record_id: string;
  title: string;
  matched_on: string;
}

export interface CopyCatalogField {
  tag: string;
  indicators: string | null;
  text: string;
}

export interface CopyCatalogCandidate {
  source: string;
  source_label: string;
  title: string;
  subtitle: string | null;
  statement_of_responsibility: string | null;
  edition: string | null;
  place: string | null;
  publisher: string | null;
  date_display: string | null;
  extent: string | null;
  record_type: RecordType;
  language: string | null;
  isbn: string | null;
  lccn: string | null;
  oclc_number: string | null;
  call_number: string | null;
  names: { heading: string; role: string }[];
  subjects: string[];
  notes: string[];
  existing: CopyCatalogExisting[];
  fields: CopyCatalogField[];
  /** The record as MARC-in-JSON, sent back unchanged to add it. */
  marc: Record<string, unknown>;
}

export interface CopyCatalogSearchResult {
  source: string;
  source_label: string;
  query: { isbn?: string; lccn?: string };
  candidates: CopyCatalogCandidate[];
}

export interface CopyCatalogAdded {
  bib_record_id: string;
  title: string;
  names_added: number;
  names_matched: number;
  subjects_added: number;
  subjects_matched: number;
  warnings: string[];
}

export type CopyCatalogIdentifier = 'isbn' | 'lccn';

export function getCopyCatalogSources(orgId: string): Promise<{ sources: CopyCatalogSource[] }> {
  return apiFetch(`${lib(orgId)}/copy-catalog/sources`);
}

export function searchCopyCatalog(
  orgId: string,
  source: string,
  kind: CopyCatalogIdentifier,
  value: string,
): Promise<CopyCatalogSearchResult> {
  return apiFetch(`${lib(orgId)}/copy-catalog/search${buildQueryString({ source, [kind]: value })}`);
}

export function addCopiedRecord(
  orgId: string,
  marc: Record<string, unknown>,
  allowDuplicate = false,
): Promise<CopyCatalogAdded> {
  return apiFetch(`${lib(orgId)}/copy-catalog/records`, json('POST', { marc, allow_duplicate: allowDuplicate }));
}

// ---------------------------------------------------------------------------
// Self-check machines (backend: routers/library_self_check.py, app/sip2/)
// ---------------------------------------------------------------------------

export type SelfCheckEncoding = 'utf-8' | 'cp850' | 'latin-1';
export const SELF_CHECK_ENCODINGS: { value: SelfCheckEncoding; label: string }[] = [
  { value: 'utf-8', label: 'UTF-8' },
  { value: 'cp850', label: 'IBM 850 (older 3M and Bibliotheca machines)' },
  { value: 'latin-1', label: 'Latin-1 (ISO 8859-1)' },
];

export interface LibrarySelfCheckAccount {
  self_check_account_id: string;
  name: string;
  /** Made by Madrona; what the machine signs in with. */
  login: string;
  /** How the library is named to the machine (SIP2 AO); null: the default. */
  institution_id: string | null;
  /** What the machine is told the library is called, now. */
  institution_sent: string;
  may_lend: boolean;
  may_take_returns: boolean;
  may_take_payments: boolean;
  requires_pin: boolean;
  shares_contact: boolean;
  encoding: SelfCheckEncoding;
  /** Addresses or networks it may sign in from; empty: anywhere. */
  allowed_networks: string[];
  is_active: boolean;
  /** The other organization that runs it; null: the library's own machine. */
  recipient_id: string | null;
  recipient_name: string | null;
  last_signed_in_at: string | null;
  last_signed_in_from: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export type LibrarySelfCheckInput = Partial<{
  name: string;
  institution_id: string | null;
  may_lend: boolean;
  may_take_returns: boolean;
  may_take_payments: boolean;
  requires_pin: boolean;
  shares_contact: boolean;
  encoding: SelfCheckEncoding;
  allowed_networks: string[];
  is_active: boolean;
  recipient_id: string | null;
}>;

export interface LibrarySelfCheckServer {
  /** Where machines connect ("host:port"), if the server says. */
  address: string | null;
  port: number;
  tls: boolean;
}

export const librarySelfCheckQueryKey = (orgId: string) => ['library-self-check', orgId] as const;

export function getLibrarySelfCheckAccounts(
  orgId: string,
): Promise<{ items: LibrarySelfCheckAccount[]; server: LibrarySelfCheckServer }> {
  return apiFetch(`${lib(orgId)}/self-check`);
}

/** Add an account. The answer has its password: the only time it is seen. */
export function addLibrarySelfCheckAccount(
  orgId: string, body: LibrarySelfCheckInput & { name: string },
): Promise<LibrarySelfCheckAccount & { password: string }> {
  return apiFetch(`${lib(orgId)}/self-check`, json('POST', body));
}

export function updateLibrarySelfCheckAccount(
  orgId: string, accountId: string, body: LibrarySelfCheckInput,
): Promise<LibrarySelfCheckAccount> {
  return apiFetch(`${lib(orgId)}/self-check/${accountId}`, json('PATCH', body));
}

/** A new password, seen once; the old one stops working at once. */
export function newLibrarySelfCheckPassword(orgId: string, accountId: string): Promise<{ login: string; password: string }> {
  return apiFetch(`${lib(orgId)}/self-check/${accountId}/password`, { method: 'POST' });
}

export function removeLibrarySelfCheckAccount(orgId: string, accountId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/self-check/${accountId}`, { method: 'DELETE' });
}

// ---------------------------------------------------------------------------
// Inventories (backend: routers/library_inventory.py, services/library_inventory.py)
// ---------------------------------------------------------------------------

/** What a scan found. */
export type LibraryInventoryOutcome =
  | 'shelf' | 'on_loan' | 'status' | 'found' | 'lost' | 'withdrawn' | 'unknown' | 'again';

export interface LibraryInventory {
  inventory_id: string;
  name: string;
  location_id: string;
  /** The location's path: "Main Library, Stacks". */
  location: string;
  call_number_from: string | null;
  call_number_to: string | null;
  notes: string | null;
  status: 'open' | 'closed';
  /** How many copies it marked missing. */
  marked_missing: number;
  started_at: string;
  started_by: string | null;
  closed_at: string | null;
  closed_by: string | null;
  scanned: number;
}

export interface LibraryInventoryCounts {
  scanned: number;
  /** Copies scanned, not counting unknown barcodes or scans of a copy again. */
  copies: number;
  by_outcome: Record<LibraryInventoryOutcome, number>;
  misplaced: number;
  out_of_order: number;
}

export interface LibraryInventoryScan {
  scan_id: string;
  barcode: string;
  outcome: LibraryInventoryOutcome;
  outcome_label: string;
  /** The copy's status when scanned. */
  item_status: string | null;
  /** Shelved outside the inventory's location or call numbers; belongs_at says where. */
  misplaced: boolean;
  belongs_at: string | null;
  /** Files before the copy scanned on the shelf just before it. */
  out_of_order: boolean;
  scanned_at: string;
  item_id: string | null;
  title: string | null;
  call_number: string | null;
  copy_label: string | null;
  location: string | null;
}

export interface LibraryInventoryDetail extends LibraryInventory {
  counts: LibraryInventoryCounts;
  /** Copies that belong here and haven't been seen yet. */
  not_seen: number;
  /** The latest scans, newest first. */
  recent: LibraryInventoryScan[];
}

export interface LibraryInventoryInput {
  name: string;
  location_id: string;
  call_number_from?: string | null;
  call_number_to?: string | null;
  notes?: string | null;
}

export type LibraryInventoryListKey =
  | 'not_seen' | 'misplaced' | 'out_of_order' | 'on_loan' | 'status' | 'found' | 'lost' | 'withdrawn' | 'unknown';

export interface LibraryInventoryResultRow {
  item_id: string | null;
  barcode: string | null;
  title: string | null;
  call_number: string | null;
  copy_label: string | null;
  location: string | null;
  /** The copy's status now. */
  status: string | null;
  outcome_label: string | null;
  item_status: string | null;
  belongs_at: string | null;
  scanned_at: string | null;
}

export interface LibraryInventoryResults {
  lists: { key: LibraryInventoryListKey; label: string; total: number; rows: LibraryInventoryResultRow[] }[];
  /** Rows shown in each list; the CSV has them all. */
  shown: number;
}

export const libraryInventoriesQueryKey = (orgId: string | undefined) => ['library-inventories', orgId];
export const libraryInventoryQueryKey = (orgId: string | undefined, inventoryId: string | undefined) =>
  ['library-inventory', orgId, inventoryId];
export const libraryInventoryResultsQueryKey = (orgId: string | undefined, inventoryId: string | undefined) =>
  ['library-inventory-results', orgId, inventoryId];

export function getLibraryInventories(orgId: string): Promise<{ items: LibraryInventory[] }> {
  return apiFetch(`${lib(orgId)}/inventories`);
}

export function startLibraryInventory(orgId: string, body: LibraryInventoryInput): Promise<LibraryInventoryDetail> {
  return apiFetch(`${lib(orgId)}/inventories`, json('POST', body));
}

export function getLibraryInventory(orgId: string, inventoryId: string): Promise<LibraryInventoryDetail> {
  return apiFetch(`${lib(orgId)}/inventories/${inventoryId}`);
}

/** Barcodes in the order they were read: at most 1,000 at a time. */
export function scanLibraryInventory(
  orgId: string, inventoryId: string, barcodes: string[],
): Promise<{ scans: LibraryInventoryScan[]; counts: LibraryInventoryCounts }> {
  return apiFetch(`${lib(orgId)}/inventories/${inventoryId}/scans`, json('POST', { barcodes }));
}

export function getLibraryInventoryResults(orgId: string, inventoryId: string): Promise<LibraryInventoryResults> {
  return apiFetch(`${lib(orgId)}/inventories/${inventoryId}/results`);
}

export async function downloadLibraryInventoryResults(
  orgId: string, inventory: Pick<LibraryInventory, 'inventory_id' | 'started_at'>,
): Promise<{ blob: Blob; filename: string }> {
  const result = await apiFetch<Blob | string>(
    `${lib(orgId)}/inventories/${inventory.inventory_id}/results${buildQueryString({ format: 'csv' })}`,
  );
  const blob = result instanceof Blob ? result : new Blob([`\ufeff${result}`], { type: 'text/csv;charset=utf-8' });
  return { blob, filename: `inventory-${inventory.started_at.slice(0, 10)}.csv` };
}

export function markLibraryInventoryMissing(
  orgId: string, inventoryId: string, itemIds: string[],
): Promise<{ marked: number; skipped: number; not_seen: number }> {
  return apiFetch(`${lib(orgId)}/inventories/${inventoryId}/mark-missing`, json('POST', { item_ids: itemIds }));
}

export function closeLibraryInventory(orgId: string, inventoryId: string): Promise<LibraryInventoryDetail> {
  return apiFetch(`${lib(orgId)}/inventories/${inventoryId}/close`, { method: 'POST' });
}

export function deleteLibraryInventory(orgId: string, inventoryId: string): Promise<void> {
  return apiFetch(`${lib(orgId)}/inventories/${inventoryId}`, { method: 'DELETE' });
}

// ---------------------------------------------------------------------------
// Labels (backend: routers/library_labels.py, services/library_labels.py)
// ---------------------------------------------------------------------------

/** A sheet of labels, in millimetres from the sheet's top left corner. */
export interface LibraryLabelLayoutFields {
  page: 'letter' | 'a4';
  columns: number;
  rows: number;
  width: number;
  height: number;
  top: number;
  left: number;
  /** From one label to the next, across and down. */
  pitch_x: number;
  pitch_y: number;
}

export interface LibraryLabelLayout extends LibraryLabelLayoutFields {
  key: string;
  name: string;
  per_sheet: number;
}

export type LibraryLabelKind = 'spine' | 'barcode';
export type LibraryLabelSymbology = 'code128' | 'code39' | 'codabar';

export interface LibraryLabelsRequest {
  kind: LibraryLabelKind;
  /** A key from the list of sheets, or "custom" with ``custom``. */
  layout: string;
  custom?: LibraryLabelLayoutFields;
  start_at: number;
  per_copy: number;
  symbology: LibraryLabelSymbology;
  include_copy: boolean;
  include_location_code: boolean;
  outline: boolean;
  /** The copies: by barcode, or those added in a period. */
  barcodes?: string[];
  added?: { start: string; end: string; location_id?: string | null };
}

export interface LibraryLabel {
  item_id: string;
  barcode: string | null;
  title: string;
  call_number: string | null;
  /** The spine label's lines. */
  spine: string[];
}

export interface LibraryLabelsPreview {
  labels: LibraryLabel[];
  /** Labels printed: copies times labels a copy. */
  count: number;
  sheets: number;
  layout: LibraryLabelLayout;
}

export function getLibraryLabelLayouts(orgId: string): Promise<{ items: LibraryLabelLayout[] }> {
  return apiFetch(`${lib(orgId)}/labels/layouts`);
}

export function previewLibraryLabels(orgId: string, body: LibraryLabelsRequest): Promise<LibraryLabelsPreview> {
  return apiFetch(`${lib(orgId)}/labels`, json('POST', { ...body, format: 'json' }));
}

export async function downloadLibraryLabels(
  orgId: string, body: LibraryLabelsRequest,
): Promise<{ blob: Blob; filename: string }> {
  const result = await apiFetch<Blob | string>(`${lib(orgId)}/labels`, json('POST', { ...body, format: 'pdf' }));
  const blob = result instanceof Blob ? result : new Blob([result], { type: 'application/pdf' });
  return { blob, filename: `${body.kind}-labels.pdf` };
}

// ---------------------------------------------------------------------------
// Batch edits of copies (backend: routers/library_batch.py, services/library_batch.py)
// ---------------------------------------------------------------------------

export interface LibraryBatchSelect {
  barcodes?: string[];
  location_id?: string | null;
  call_number_from?: string | null;
  call_number_to?: string | null;
  material_type_id?: string | null;
  status?: string | null;
}

export interface LibraryBatchFlag {
  set: boolean;
  reason?: string | null;
}

/** Only the fields sent change; null clears one that may be empty. */
export interface LibraryBatchChanges {
  location_id?: string | null;
  temporary_location_id?: string | null;
  material_type_id?: string | null;
  loan_type_id?: string | null;
  temporary_loan_type_id?: string | null;
  status?: string;
  withdrawn?: LibraryBatchFlag;
  damaged?: LibraryBatchFlag;
  not_for_loan?: LibraryBatchFlag;
  restricted?: LibraryBatchFlag;
  note?: { note_type: CopyNoteType; text: string; is_private?: boolean | null };
}

export interface LibraryBatchCopy {
  item_id: string;
  barcode: string | null;
  title: string;
  call_number: string | null;
  changes: { field: string; before: string; after: string }[];
  note_added: boolean;
  /** Why this copy can't be changed. */
  refused: string | null;
}

export interface LibraryBatchResult {
  /** The first copies; the counts are of them all. */
  copies: LibraryBatchCopy[];
  total: number;
  changed: number;
  unchanged: number;
  refused: number;
  applied: boolean;
}

export function batchEditLibraryItems(
  orgId: string, select: LibraryBatchSelect, changes: LibraryBatchChanges, apply: boolean,
): Promise<LibraryBatchResult> {
  return apiFetch(`${lib(orgId)}/items/batch`, json('POST', { select, changes, apply }));
}

// ---------------------------------------------------------------------------
// Covers by ISBN (backend: routers/library_covers.py, services/library_covers.py)
// ---------------------------------------------------------------------------

export interface LibraryCovers {
  /** Covers by ISBN are on for this server. */
  enabled: boolean;
  source: string;
  /** Records looked up in one run. */
  per_run: number;
  with_isbn: number;
  with_cover: number;
  /** With an ISBN, no cover, and not looked up lately. */
  to_check: number;
}

export type LibraryCoverResult = 'added' | 'has_cover' | 'no_isbn' | 'not_found';

export const libraryCoversQueryKey = (orgId: string | undefined) => ['library-covers', orgId];

export function getLibraryCovers(orgId: string): Promise<LibraryCovers> {
  return apiFetch(`${lib(orgId)}/covers`);
}

export function startLibraryCoverRun(orgId: string): Promise<{ queued: boolean; to_check: number }> {
  return apiFetch(`${lib(orgId)}/covers/fetch`, { method: 'POST' });
}

export function findLibraryRecordCover(
  orgId: string, recordId: string,
): Promise<{ result: LibraryCoverResult; media_id: string | null }> {
  return apiFetch(`${lib(orgId)}/records/${recordId}/cover`, { method: 'POST' });
}

// ---------------------------------------------------------------------------
// Fast add at the loan desk (backend: routers/library_fast_add.py, services/library_fast_add.py)
// ---------------------------------------------------------------------------

export interface LibraryFastAddInput {
  barcode: string;
  title: string;
  author?: string | null;
  call_number?: string | null;
  record_type?: RecordType;
  location_id?: string | null;
  material_type_id?: string | null;
  loan_type_id?: string | null;
}

export interface LibraryFastAdded {
  bib_record_id: string;
  holding_id: string;
  item_id: string;
  barcode: string;
  title: string;
}

export interface LibraryToCatalogRecord {
  bib_record_id: string;
  title: string;
  statement_of_responsibility: string | null;
  record_type: string;
  barcodes: string[];
  created_at: string;
  created_by: string | null;
}

/** The desk's answer for a barcode no copy has (routers/library_loans.py). */
export const NO_SUCH_COPY = 'No copy in this library has that barcode';

export const libraryToCatalogQueryKey = (orgId: string | undefined) => ['library-to-catalog', orgId];

export function fastAddLibraryCopy(orgId: string, body: LibraryFastAddInput): Promise<LibraryFastAdded> {
  return apiFetch(`${lib(orgId)}/fast-add`, json('POST', body));
}

export function getLibraryToCatalog(orgId: string): Promise<{ items: LibraryToCatalogRecord[]; total: number }> {
  return apiFetch(`${lib(orgId)}/to-catalog`);
}

// ---------------------------------------------------------------------------
// Notices printed as letters (backend: routers/library_notices.py /letters,
// services/library_notice_letters.py)
// ---------------------------------------------------------------------------

export interface LibraryNoticeLetter {
  batch_id: string;
  kind: LibraryNoticeKind;
  kind_label: string;
  patron_id: string | null;
  patron: string | null;
  card_number: string | null;
  /** The patron has a postal address to send it to. */
  has_address: boolean;
  /** Loans or holds the letter is about. */
  items: number;
  printed_at?: string | null;
}

export const libraryNoticeLettersQueryKey = (orgId: string | undefined) => ['library-notice-letters', orgId];

export function getLibraryNoticeLetters(
  orgId: string,
): Promise<{ waiting: LibraryNoticeLetter[]; printed: LibraryNoticeLetter[] }> {
  return apiFetch(`${lib(orgId)}/notices/letters`);
}

/** Print letters: those named (printed before or not), or every one waiting. Each is marked printed. */
export async function printLibraryNoticeLetters(
  orgId: string, body: { batch_ids?: string[]; page: 'letter' | 'a4' },
): Promise<{ blob: Blob; filename: string }> {
  const result = await apiFetch<Blob | string>(`${lib(orgId)}/notices/letters`, json('POST', body));
  const blob = result instanceof Blob ? result : new Blob([result], { type: 'application/pdf' });
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return { blob, filename: `notices-${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}.pdf` };
}

// ---------------------------------------------------------------------------
// Moving from another system: copies and open loans (routers/library_loads.py)
// ---------------------------------------------------------------------------

/** Rows one load takes: a larger file is previewed whole, then loaded in parts of this many. */
export const LOAD_PART_ROWS = 5000;

export interface LibraryLoadLine {
  /** The line of the file the row starts on; the header is line 1. */
  line: number;
  message: string;
}

export interface LibraryCopyLoad {
  dry_run: boolean;
  /** Copies' rows in the file; those added; those whose barcode a copy here has, left alone. */
  rows: number;
  create: number;
  skip: number;
  new_holdings: number;
  ignored_columns: string[];
  /** The first 200 problems, by line; any stops the load. */
  problems: LibraryLoadLine[];
  problems_total: number;
  /** Counts of the copies added, to set beside the old system's own. */
  matched_by: { key: string; label: string; copies: number }[];
  by_location: { location: string | null; copies: number }[];
  by_status: { status: string; label: string; copies: number }[];
  withdrawn: number;
  /** The first 200 copies added. */
  copies: { line: number; barcode: string; title: string; location: string | null; matched_by: string }[];
}

export interface LibraryLoanLoad {
  dry_run: boolean;
  /** Loans' rows in the file; those lent; those on loan here to the patron already, left alone. */
  rows: number;
  create: number;
  skip: number;
  overdue: number;
  without_policy: number;
  ignored_columns: string[];
  problems: LibraryLoadLine[];
  problems_total: number;
  /** Loans that load, with something to know about them. */
  warnings: LibraryLoadLine[];
  warnings_total: number;
  /** policy null: loans no circulation rule lends, loaded without a policy. */
  by_policy: { policy: string | null; loans: number }[];
  /** The first 200 loans lent. */
  loans: {
    line: number; card_number: string; patron: string; barcode: string; title: string;
    loaned_at: string; due_at: string; policy: string | null;
  }[];
}

function loadForm(file: File, dryRun: boolean) {
  const form = new FormData();
  form.append('file', file);
  form.append('dry_run', dryRun ? 'true' : 'false');
  return form;
}

export function previewCopyLoad(orgId: string, file: File): Promise<LibraryCopyLoad> {
  return apiFetch(`${lib(orgId)}/items/load`, { method: 'POST', body: loadForm(file, true) });
}

export function runCopyLoad(orgId: string, file: File): Promise<LibraryCopyLoad> {
  return apiFetch(`${lib(orgId)}/items/load`, { method: 'POST', body: loadForm(file, false) });
}

export function previewLoanLoad(orgId: string, file: File): Promise<LibraryLoanLoad> {
  return apiFetch(`${lib(orgId)}/loans/load`, { method: 'POST', body: loadForm(file, true) });
}

export function runLoanLoad(orgId: string, file: File): Promise<LibraryLoanLoad> {
  return apiFetch(`${lib(orgId)}/loans/load`, { method: 'POST', body: loadForm(file, false) });
}

/** Rows a past-loans load takes at a time (services/library_history_load.py MAX_LOAD): past loans aren't audited
 * one by one, so a part can be larger. */
export const HISTORY_PART_ROWS = 20_000;

export interface LibraryHistoryLoad {
  dry_run: boolean;
  /** Loans' rows in the file; those added; those here already, left alone; those of copies not here, skipped. */
  rows: number;
  create: number;
  skip: number;
  unknown: number;
  /** Added with a borrower key: the card number is a patron's here. */
  with_borrower: number;
  ignored_columns: string[];
  problems: LibraryLoadLine[];
  problems_total: number;
  warnings: LibraryLoadLine[];
  warnings_total: number;
  by_year: { year: number; loans: number }[];
  /** category null: loans counted under no category. */
  by_category: { category: string | null; loans: number }[];
  /** The first 200 loans added. */
  loans: { line: number; barcode: string; title: string; loaned_at: string; returned_at: string; category: string | null }[];
}

export function previewHistoryLoad(orgId: string, file: File): Promise<LibraryHistoryLoad> {
  return apiFetch(`${lib(orgId)}/loans/history/load`, { method: 'POST', body: loadForm(file, true) });
}

export function runHistoryLoad(orgId: string, file: File): Promise<LibraryHistoryLoad> {
  return apiFetch(`${lib(orgId)}/loans/history/load`, { method: 'POST', body: loadForm(file, false) });
}

// ---------------------------------------------------------------------------
// Patron data going to other organizations (routers/library_sharing.py)
// ---------------------------------------------------------------------------

export type ConsentMethod = 'desk' | 'form' | 'email' | 'telephone';
export const CONSENT_METHODS: { value: ConsentMethod; label: string }[] = [
  { value: 'desk', label: 'At the desk' },
  { value: 'form', label: 'On a signed form' },
  { value: 'email', label: 'By email' },
  { value: 'telephone', label: 'By telephone' },
];

export interface LibraryRecipient {
  recipient_id: string;
  name: string;
  /** What it gets patron data for, as patrons are told when asked to agree. */
  purpose: string;
  contact: string | null;
  is_active: boolean;
  /** Patrons who consent now. */
  consenting: number;
  /** The SIP2 accounts it runs. */
  accounts: string[];
  /** Named by consents, accounts or the log: it can only be taken out of use. */
  in_use: boolean;
  created_at: string;
  updated_at: string;
}

export type LibraryRecipientInput = Partial<{ name: string; purpose: string; contact: string | null; is_active: boolean }>;

export interface LibraryConsent {
  consent_id: string;
  recipient_id: string;
  recipient: string;
  given_at: string;
  given_by: string | null;
  given_how: ConsentMethod;
  given_how_label: string;
  note: string | null;
  withdrawn_at: string | null;
  withdrawn_by: string | null;
  withdrawn_how: ConsentMethod | null;
  withdrawn_how_label: string | null;
}

export interface LibraryDisclosure {
  disclosure_id: string;
  at: string;
  channel: 'sip2' | 'export';
  /** The library's day, for a SIP2 disclosure: those are logged by the day, and `at` is its start. */
  on?: string | null;
  /** null: downloaded for the library's own use. */
  recipient_id: string | null;
  recipient: string | null;
  /** The SIP2 account, or the staff member who downloaded it. */
  account: string | null;
  by: string | null;
  patron_id: string | null;
  patron: string | null;
  card_number: string | null;
  patrons: number;
  what: string;
}

export interface LibraryPatronSharing {
  recipients: { recipient_id: string; name: string; purpose: string; is_active: boolean; consent: LibraryConsent | null }[];
  /** Every consent, newest first, withdrawn ones too. */
  history: LibraryConsent[];
  /** The latest 50 disclosures about the patron, and how many there are. */
  disclosures: LibraryDisclosure[];
  disclosures_total: number;
}

export const libraryRecipientsQueryKey = (orgId: string) => ['library-recipients', orgId] as const;

export function getLibraryRecipients(orgId: string): Promise<{ items: LibraryRecipient[] }> {
  return apiFetch(`${lib(orgId)}/recipients`);
}

export function addLibraryRecipient(
  orgId: string, body: LibraryRecipientInput & { name: string; purpose: string },
): Promise<LibraryRecipient> {
  return apiFetch(`${lib(orgId)}/recipients`, json('POST', body));
}

export function updateLibraryRecipient(orgId: string, recipientId: string, body: LibraryRecipientInput): Promise<LibraryRecipient> {
  return apiFetch(`${lib(orgId)}/recipients/${recipientId}`, json('PATCH', body));
}

export function removeLibraryRecipient(orgId: string, recipientId: string): Promise<{ message: string }> {
  return apiFetch(`${lib(orgId)}/recipients/${recipientId}`, { method: 'DELETE' });
}

export function getPatronSharing(orgId: string, patronId: string): Promise<LibraryPatronSharing> {
  return apiFetch(`${lib(orgId)}/patrons/${patronId}/sharing`);
}

export function givePatronConsent(
  orgId: string, patronId: string, body: { recipient_id: string; how: ConsentMethod; note?: string | null },
): Promise<LibraryPatronSharing> {
  return apiFetch(`${lib(orgId)}/patrons/${patronId}/consents`, json('POST', body));
}

export function withdrawPatronConsent(
  orgId: string, patronId: string, consentId: string, how: ConsentMethod,
): Promise<LibraryPatronSharing> {
  return apiFetch(`${lib(orgId)}/patrons/${patronId}/consents/${consentId}/withdraw`, json('POST', { how }));
}

export interface LibraryDisclosureFilters {
  patron_id?: string;
  recipient_id?: string;
  channel?: 'sip2' | 'export';
  own_use?: boolean;
  start?: string;
  end?: string;
  limit?: number;
  offset?: number;
}

export function getLibraryDisclosures(
  orgId: string, filters: LibraryDisclosureFilters = {},
): Promise<{ items: LibraryDisclosure[]; total: number }> {
  return apiFetch(`${lib(orgId)}/disclosures${buildQueryString(filters)}`);
}

// ---------------------------------------------------------------------------
// Staff shown patrons' details (routers/library_reads.py)
// ---------------------------------------------------------------------------

/** What of a patron's a member of staff was shown (models.library.LIBRARY_PATRON_READ_WHAT). */
export type PatronReadWhat =
  | 'record' | 'list' | 'loans' | 'holds' | 'requests' | 'charges' | 'notices' | 'visits' | 'blocks'
  | 'sharing' | 'history' | 'reports' | 'reads';

export interface LibraryPatronRead {
  read_id: string;
  /** The library's day: the log keeps no moment. */
  day: string;
  user_id: string | null;
  /** null: the member of staff was deleted. */
  by: string | null;
  /** null: the patron was deleted. */
  patron_id: string | null;
  patron: string | null;
  card_number: string | null;
  what: PatronReadWhat;
  what_label: string;
  times: number;
}

export interface LibraryPatronReadFilters {
  patron_id?: string;
  user_id?: string;
  what?: PatronReadWhat;
  start?: string;
  end?: string;
  limit?: number;
  offset?: number;
}

export function getLibraryPatronReads(
  orgId: string, filters: LibraryPatronReadFilters = {},
): Promise<{ items: LibraryPatronRead[]; total: number; kept_days: number | null }> {
  return apiFetch(`${lib(orgId)}/patron-reads${buildQueryString(filters)}`);
}

export function getLibraryPatronReadStaff(orgId: string): Promise<{ items: { user_id: string; name: string }[] }> {
  return apiFetch(`${lib(orgId)}/patron-reads/staff`);
}

/** The log as a CSV file: every row the filters find, up to 50,000. Downloading it is logged. */
export async function downloadLibraryPatronReads(
  orgId: string, filters: Omit<LibraryPatronReadFilters, 'limit' | 'offset'>,
): Promise<{ blob: Blob; filename: string }> {
  const result = await apiFetch<Blob | string>(
    `${lib(orgId)}/patron-reads${buildQueryString({ ...filters, format: 'csv' })}`,
  );
  // Spreadsheets read a CSV file as UTF-8 only with a byte-order mark.
  const blob = result instanceof Blob
    ? result
    : new Blob([String.fromCharCode(0xfeff) + result], { type: 'text/csv;charset=utf-8' });
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return { blob, filename: `patron-reads-${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}.csv` };
}
