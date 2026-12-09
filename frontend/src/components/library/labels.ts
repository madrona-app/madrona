import type { BibHolding, BibItem } from '../../lib/api/library';

/** "Holding 1: Stacks, HV1593 .M38" — names a holding in headings and buttons. */
export function holdingLabel(h: BibHolding, index: number): string {
  const detail = [h.location_name, h.call_number].filter(Boolean).join(', ');
  return detail ? `Holding ${index + 1}: ${detail}` : `Holding ${index + 1}`;
}

/** "copy T0001" / "copy v.3" / "copy 2" — names a copy in buttons. */
export function itemLabel(item: BibItem, index: number): string {
  if (item.barcode) return `copy ${item.barcode}`;
  if (item.enumeration) return `copy ${item.enumeration}`;
  return `copy ${index + 1}`;
}
