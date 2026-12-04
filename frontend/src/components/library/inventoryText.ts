/**
 * Inventory wording shared by the inventory pages
 * (pages/library/LibraryInventoriesPage.tsx, LibraryInventoryPage.tsx).
 */
import type { LibraryInventory, LibraryInventoryScan } from '../../lib/api/library';

/** The call numbers an inventory takes: "QA76 to QA80", "All call numbers". */
export function rangeText(inventory: Pick<LibraryInventory, 'call_number_from' | 'call_number_to'>): string {
  const { call_number_from: from, call_number_to: to } = inventory;
  if (from && to) return from === to ? `${from} only` : `${from} to ${to}`;
  if (from) return `${from} onwards`;
  if (to) return `up to ${to}`;
  return 'All call numbers';
}

/** What a scan found, in a sentence: the copy, then what it is doing. */
export function scanSentence(scan: LibraryInventoryScan): string {
  const what = [scan.barcode, scan.title].filter(Boolean).join(', ');
  const notes = [scan.outcome_label];
  if (scan.outcome === 'status' && scan.item_status) notes[0] = `${scan.outcome_label} (${scan.item_status})`;
  if (scan.misplaced) notes.push(`shelved elsewhere: belongs at ${scan.belongs_at ?? 'another location'}`);
  if (scan.out_of_order) notes.push('out of shelf order');
  return `${what}: ${notes.join('; ')}.`;
}

/** A scan staff should do something about: shelved elsewhere, out of order,
 * or anything but a copy on the shelf. */
export function needsAttention(scan: LibraryInventoryScan): boolean {
  return scan.misplaced || scan.out_of_order || !['shelf', 'found', 'again'].includes(scan.outcome);
}
