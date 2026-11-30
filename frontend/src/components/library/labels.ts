import type { BibHolding, BibItem } from '../../lib/api/library';

/** "Holding 1: Stacks, HV1593 .M38" — names a holding in headings and buttons. */
export function holdingLabel(h: BibHolding, index: number): string {
  const detail = [h.location_name, h.call_number].filter(Boolean).join(', ');
  return detail ? `Holding ${index + 1}: ${detail}` : `Holding ${index + 1}`;
}

/** "item T0001" / "item v.3" / "item 2" — names an item in buttons. */
export function itemLabel(item: BibItem, index: number): string {
  if (item.barcode) return `item ${item.barcode}`;
  if (item.enumeration) return `item ${item.enumeration}`;
  return `item ${index + 1}`;
}
