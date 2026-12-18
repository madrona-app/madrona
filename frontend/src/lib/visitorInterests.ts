/** A visitor's interests, as staff and the visitor both read them. */

export type InterestKind = 'creator' | 'style_period' | 'subject' | 'creation_place' | 'material' | 'exhibition';
export type InterestHow = 'asked' | 'scanned' | 'opened';

/** A creator, period, place, subject, material or exhibition in the museum's
 * catalogue, with the objects the visitor met it through. */
export interface VisitorInterest {
  kind: InterestKind;
  label: string;
  /** The catalogue record, when the object is linked to one. */
  record_id: string | null;
  object_count: number;
  last_at: string;
  objects: Array<{
    object_id: string;
    object_number: string | null;
    title: string | null;
    how: InterestHow;
    last_at: string;
  }>;
}

export interface InterestLabels {
  kinds: Record<InterestKind, string>;
  how: Record<InterestHow, string>;
}
